#!/usr/bin/env python3
"""每日定时任务调度器 — fetch → analyze → backtest → 告警。

用法:
    python3 run_daily.py --market hk      港股开盘后运行
    python3 run_daily.py --market us      美股收盘后运行
    python3 run_daily.py --market all     全部
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# 确保能 import 同目录模块
sys.path.insert(0, str(Path(__file__).parent))

from cli import (
    load_watchlist, save_watchlist, fetch_history, load_existing_keys,
    CSV_PATH, CSV_FIELDS, DATA_DIR, load_csv_data,
    calc_ma, calc_rsi, calc_volatility,
)
import backtest as bt
import alert

# ------------------------------------------------------------------ #
# 按市场过滤 watchlist
# ------------------------------------------------------------------ #

def filter_watchlist(wl: dict[str, str], market: str) -> dict[str, str]:
    if market == "all":
        return wl
    if market == "hk":
        return {s: n for s, n in wl.items() if s.endswith(".HK")}
    if market == "us":
        return {s: n for s, n in wl.items() if not s.endswith(".HK")}
    return wl


# ------------------------------------------------------------------ #
# 信号检测
# ------------------------------------------------------------------ #

def detect_signals(data: dict[str, list[dict]]) -> list[str]:
    """扫描所有标的，返回告警信号列表。"""
    signals = []

    for sym, rows in data.items():
        if not rows:
            continue
        name = rows[-1]["name"]
        closes = [r["close"] for r in rows if r["close"] is not None]
        if len(closes) < 15:
            continue

        cur = closes[-1]
        rsi_val = calc_rsi(closes)
        vol = calc_volatility(closes)
        ma5 = calc_ma(closes, 5)
        ma20 = calc_ma(closes, 20)
        chg_1d = rows[-1].get("change_pct")
        try:
            chg_1d = float(chg_1d) if chg_1d else None
        except (ValueError, TypeError):
            chg_1d = None

        tag = f"{name}({sym})"

        # RSI 超买/超卖
        if rsi_val is not None:
            if rsi_val > 70:
                signals.append(f"⚠ {tag} RSI={rsi_val:.1f} 超买，可能见顶")
            elif rsi_val < 30:
                signals.append(f"🟢 {tag} RSI={rsi_val:.1f} 超卖，可能反弹")

        # 均线金叉/死叉
        if ma5 and ma20:
            prev_closes = closes[:-1]
            prev_ma5 = calc_ma(prev_closes, 5)
            prev_ma20 = calc_ma(prev_closes, 20)
            if prev_ma5 and prev_ma20:
                if prev_ma5 <= prev_ma20 and ma5 > ma20:
                    signals.append(f"📈 {tag} 金叉! MA5={ma5:.2f} 上穿 MA20={ma20:.2f}")
                elif prev_ma5 >= prev_ma20 and ma5 < ma20:
                    signals.append(f"📉 {tag} 死叉! MA5={ma5:.2f} 下穿 MA20={ma20:.2f}")

        # 单日暴跌 > 8%
        if chg_1d is not None and chg_1d < -8:
            signals.append(f"💥 {tag} 单日暴跌 {chg_1d:+.2f}%，关注反弹机会")

        # 单日暴涨 > 10%
        if chg_1d is not None and chg_1d > 10:
            signals.append(f"🚀 {tag} 单日暴涨 {chg_1d:+.2f}%，注意追高风险")

        # 波动率极高
        if vol is not None and vol > 100:
            signals.append(f"⚡ {tag} 波动率 {vol:.0f}%，控制仓位")

    # 油价见顶信号 (WTI-布伦特价差反转 + RSI > 65)
    wti_rows = data.get("CL=F", [])
    brt_rows = data.get("BZ=F", [])
    if wti_rows and brt_rows:
        wti_close = wti_rows[-1]["close"]
        brt_close = brt_rows[-1]["close"]
        wti_closes = [r["close"] for r in wti_rows if r["close"] is not None]
        wti_rsi = calc_rsi(wti_closes)
        if wti_close and brt_close and wti_close > brt_close and wti_rsi and wti_rsi > 65:
            spread = wti_close - brt_close
            signals.append(f"🛢 油价见顶信号! WTI(${wti_close:.2f})反超布伦特(${brt_close:.2f}) 价差${spread:.2f}, RSI={wti_rsi:.1f}")

    return signals


# ------------------------------------------------------------------ #
# 生成报告
# ------------------------------------------------------------------ #

def generate_report(data: dict[str, list[dict]], market: str) -> str:
    """生成简明文字报告。"""
    lines = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines.append(f"📊 股票日报 ({market.upper()}) — {now}")
    lines.append("")

    # 涨跌排行
    changes = []
    for sym, rows in data.items():
        if not rows:
            continue
        chg = rows[-1].get("change_pct")
        try:
            chg = float(chg) if chg else None
        except (ValueError, TypeError):
            chg = None
        if chg is not None:
            changes.append((sym, rows[-1]["name"], rows[-1]["close"], chg))

    changes.sort(key=lambda x: x[3], reverse=True)

    lines.append("涨跌排行:")
    for sym, name, price, chg in changes[:5]:
        lines.append(f"  📈 {name}({sym}) {price:.2f} ({chg:+.2f}%)")
    lines.append("  ---")
    for sym, name, price, chg in changes[-3:]:
        lines.append(f"  📉 {name}({sym}) {price:.2f} ({chg:+.2f}%)")

    return "\n".join(lines)


# ------------------------------------------------------------------ #
# 主流程
# ------------------------------------------------------------------ #

def run(market: str):
    print(f"{'='*50}")
    print(f"  Stock Tracker Daily Run — {market.upper()}")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}\n")

    # Step 1: Fetch
    print("[1/4] 数据采集...")
    wl = load_watchlist()
    filtered = filter_watchlist(wl, market)
    print(f"  市场: {market}, 标的: {len(filtered)} 只")

    existing = load_existing_keys()
    file_exists = CSV_PATH.exists()
    total_new = 0

    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            writer.writeheader()

        for symbol, name in filtered.items():
            rows = fetch_history(symbol, name, "5d")
            new = 0
            for row in rows:
                key = f"{row['date']}|{row['symbol']}"
                if key not in existing:
                    writer.writerow(row)
                    existing.add(key)
                    new += 1
            if rows:
                latest = rows[-1]
                chg = f"{latest['change_pct']:+.2f}%" if latest["change_pct"] else "--"
                print(f"  ✓ {name}({symbol}): {latest['close']} ({chg}) [+{new}条]")
            total_new += new

    print(f"  新增 {total_new} 条\n")

    # Step 2: Analyze & detect signals
    print("[2/4] 技术分析 & 信号检测...")
    data = load_csv_data()
    signals = detect_signals(data)
    if signals:
        print(f"  发现 {len(signals)} 个信号:")
        for s in signals:
            print(f"    {s}")
    else:
        print("  无异常信号")
    print()

    # Step 3: Backtest
    print("[3/4] 策略回测...")
    for sid in bt.STRATEGIES:
        cls = bt.STRATEGIES[sid]
        strategy = cls()
        result = strategy.run()
        ret = result.total_return
        trades = result.total_trades
        print(f"  {strategy.name}: {ret:+.2f}% ({trades}笔交易)")
    print()

    # Step 4: Alert
    print("[4/4] 发送告警...")
    report = generate_report(data, market)

    if signals:
        alert_title = f"🚨 股票信号 ({len(signals)}个) — {market.upper()}"
        alert_content = report + "\n\n信号:\n" + "\n".join(signals)
        alert.send_alert(alert_title, alert_content)
    else:
        print("  无信号，不发送告警")
        # 仍然打印报告到stdout
        print(f"\n{report}")

    print(f"\n{'='*50}")
    print(f"  完成 — {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*50}")


def main():
    parser = argparse.ArgumentParser(description="Stock Tracker 每日定时任务")
    parser.add_argument("--market", choices=["hk", "us", "all"], default="all",
                        help="市场: hk=港股, us=美股, all=全部")
    args = parser.parse_args()
    run(args.market)


if __name__ == "__main__":
    main()
