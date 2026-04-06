#!/usr/bin/env python3
"""股票数据分析 — 读取 CSV 计算技术指标并输出报告。"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
CSV_PATH = DATA_DIR / "daily.csv"


def load_data() -> dict[str, list[dict]]:
    """按 symbol 分组加载数据，按日期排序。"""
    if not CSV_PATH.exists():
        print("暂无数据，请先运行 fetch.py 采集。")
        sys.exit(1)

    groups = defaultdict(list)
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            row["close"] = float(row["close"]) if row["close"] else None
            row["high"] = float(row["high"]) if row["high"] else None
            row["low"] = float(row["low"]) if row["low"] else None
            row["volume"] = int(row["volume"]) if row["volume"] else 0
            row["change_pct"] = float(row["change_pct"]) if row["change_pct"] else None
            groups[row["symbol"]].append(row)

    # 去重（同一天只保留最后一条）并排序
    for sym in groups:
        seen = {}
        for row in groups[sym]:
            seen[row["date"]] = row
        groups[sym] = sorted(seen.values(), key=lambda r: r["date"])

    return dict(groups)


def ma(closes: list[float], period: int) -> float | None:
    """计算移动平均线。"""
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def rsi(closes: list[float], period: int = 14) -> float | None:
    """计算 RSI。"""
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains.append(diff)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(diff))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def volatility(closes: list[float], period: int = 20) -> float | None:
    """计算波动率（日收益率标准差 * sqrt(252)，年化）。"""
    if len(closes) < period + 1:
        return None
    returns = []
    for i in range(-period, 0):
        if closes[i - 1] != 0:
            returns.append((closes[i] - closes[i - 1]) / closes[i - 1])
    if not returns:
        return None
    avg = sum(returns) / len(returns)
    var = sum((r - avg) ** 2 for r in returns) / len(returns)
    return round((var ** 0.5) * (252 ** 0.5) * 100, 1)


def analyze_one(symbol: str, rows: list[dict]):
    """分析单只标的。"""
    name = rows[-1]["name"]
    closes = [r["close"] for r in rows if r["close"] is not None]

    if len(closes) < 2:
        print(f"\n{'='*50}")
        print(f"{name} ({symbol}) — 数据不足（仅 {len(closes)} 天）")
        return

    cur = closes[-1]
    ma5 = ma(closes, 5)
    ma10 = ma(closes, 10)
    ma20 = ma(closes, 20)
    rsi_val = rsi(closes)
    vol = volatility(closes)

    # 最近涨跌
    chg_1d = rows[-1]["change_pct"]
    chg_5d = ((cur - closes[-6]) / closes[-6] * 100) if len(closes) >= 6 else None
    chg_20d = ((cur - closes[-21]) / closes[-21] * 100) if len(closes) >= 21 else None

    # 区间高低
    high_20 = max(closes[-20:]) if len(closes) >= 20 else max(closes)
    low_20 = min(closes[-20:]) if len(closes) >= 20 else min(closes)

    print(f"\n{'='*50}")
    print(f"{name} ({symbol})")
    print(f"{'='*50}")
    print(f"  现价:     {cur:.2f}")
    print(f"  今日涨跌: {chg_1d:+.2f}%" if chg_1d else "  今日涨跌: --")
    if chg_5d is not None:
        print(f"  5日涨跌:  {chg_5d:+.2f}%")
    if chg_20d is not None:
        print(f"  20日涨跌: {chg_20d:+.2f}%")

    print(f"\n  均线:")
    if ma5:
        pos = "上方" if cur > ma5 else "下方"
        print(f"    MA5:  {ma5:.2f}  (股价在{pos}, 偏离 {(cur/ma5-1)*100:+.1f}%)")
    if ma10:
        pos = "上方" if cur > ma10 else "下方"
        print(f"    MA10: {ma10:.2f}  (股价在{pos}, 偏离 {(cur/ma10-1)*100:+.1f}%)")
    if ma20:
        pos = "上方" if cur > ma20 else "下方"
        print(f"    MA20: {ma20:.2f}  (股价在{pos}, 偏离 {(cur/ma20-1)*100:+.1f}%)")

    if rsi_val is not None:
        if rsi_val > 70:
            signal = "超买 ⚠️"
        elif rsi_val < 30:
            signal = "超卖 🟢"
        else:
            signal = "中性"
        print(f"\n  RSI(14): {rsi_val}  ({signal})")

    if vol is not None:
        risk = "高" if vol > 80 else ("中" if vol > 40 else "低")
        print(f"  年化波动率: {vol}%  (风险: {risk})")

    print(f"\n  近20日区间: {low_20:.2f} — {high_20:.2f}")
    if high_20 != low_20:
        position = (cur - low_20) / (high_20 - low_20) * 100
        print(f"  当前位置:   {position:.0f}% (0%=最低, 100%=最高)")

    # 趋势判断
    print(f"\n  综合信号: ", end="")
    signals = []
    if ma5 and ma20:
        if ma5 > ma20:
            signals.append("短期均线在长期上方(多头)")
        else:
            signals.append("短期均线在长期下方(空头)")
    if rsi_val and rsi_val > 70:
        signals.append("RSI 超买，注意回调风险")
    elif rsi_val and rsi_val < 30:
        signals.append("RSI 超卖，可能有反弹机会")
    if vol and vol > 80:
        signals.append("波动率极高，控制仓位")

    if signals:
        print(" | ".join(signals))
    else:
        print("数据不足，暂无信号")


def run():
    data = load_data()
    total_records = sum(len(v) for v in data.values())
    print(f"已加载 {len(data)} 只标的, 共 {total_records} 条记录")
    print(f"数据文件: {CSV_PATH}")

    for symbol, rows in sorted(data.items()):
        analyze_one(symbol, rows)

    print(f"\n{'='*50}")
    print("提示: 数据越多分析越准确，建议每个交易日运行一次 fetch.py")


if __name__ == "__main__":
    run()
