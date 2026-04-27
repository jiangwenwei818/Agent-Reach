#!/usr/bin/env python3
"""标准化技术面分析 — 单一入口，一次输出完整分析。

用法:
    python3 tech_analysis.py PLTR
    python3 tech_analysis.py 2513.HK
"""

from __future__ import annotations

import csv
import json
import sys
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

LOCAL_CSV = Path(__file__).parent / "data" / "daily.csv"


def fetch_from_local_csv(symbol: str) -> list[dict]:
    """从本地CSV读取历史数据。"""
    if not LOCAL_CSV.exists():
        return []
    bars = []
    with open(LOCAL_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["symbol"] != symbol:
                continue
            try:
                c = float(row["close"])
                bars.append({
                    "date": row["date"],
                    "open": float(row["open"]) if row["open"] else c,
                    "high": float(row["high"]) if row["high"] else c,
                    "low": float(row["low"]) if row["low"] else c,
                    "close": c,
                    "volume": int(row["volume"]) if row["volume"] else 0,
                })
            except (ValueError, KeyError):
                continue
    # 去重并排序
    seen = {}
    for b in bars:
        seen[b["date"]] = b
    return sorted(seen.values(), key=lambda b: b["date"])


def fetch_from_yahoo(symbol: str, range_: str = "6mo") -> list[dict]:
    """从Yahoo拉取历史数据。"""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range={range_}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())
    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    ts = result["timestamp"]
    bars = []
    for i, t in enumerate(ts):
        c = quote["close"][i]
        if c is None:
            continue
        bars.append({
            "date": datetime.fromtimestamp(t).strftime("%Y-%m-%d"),
            "open": quote["open"][i] or c,
            "high": quote["high"][i] or c,
            "low": quote["low"][i] or c,
            "close": c,
            "volume": quote["volume"][i] or 0,
        })
    return bars


def fetch_history(symbol: str, range_: str = "6mo") -> list[dict]:
    """优先用本地CSV，不足时回退Yahoo。"""
    local_bars = fetch_from_local_csv(symbol)
    try:
        yahoo_bars = fetch_from_yahoo(symbol, range_)
    except Exception:
        yahoo_bars = []

    # 选数据多的那个
    if len(local_bars) >= len(yahoo_bars) and len(local_bars) >= 20:
        return local_bars
    if len(yahoo_bars) > len(local_bars):
        return yahoo_bars
    return local_bars or yahoo_bars


def calc_ma(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def calc_atr(bars: list[dict], period: int = 14) -> float | None:
    """ATR(14) 平均真实波幅。"""
    if len(bars) < period + 1:
        return None
    trs = []
    for i in range(-period, 0):
        h = bars[i]["high"]
        l = bars[i]["low"]
        c_prev = bars[i - 1]["close"]
        tr = max(h - l, abs(h - c_prev), abs(l - c_prev))
        trs.append(tr)
    return sum(trs) / period


def calc_volatility(closes: list[float], period: int = 20) -> float | None:
    if len(closes) < period + 1:
        return None
    rets = [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(-period, 0)]
    avg = sum(rets) / len(rets)
    var = sum((r - avg) ** 2 for r in rets) / len(rets)
    return (var ** 0.5) * (252 ** 0.5) * 100


def find_support_resistance(closes: list[float], cur: float) -> dict:
    """找出价格密集成交区。"""
    bucket_size = max(1, round(cur * 0.02))  # 2%为单位
    buckets = Counter()
    for c in closes:
        bucket = round(c / bucket_size) * bucket_size
        buckets[bucket] += 1
    sorted_b = sorted(buckets.items())
    support = [p for p, _ in sorted_b if p < cur][-3:] if any(p < cur for p, _ in sorted_b) else []
    resistance = [p for p, _ in sorted_b if p > cur][:3] if any(p > cur for p, _ in sorted_b) else []
    return {"support": support, "resistance": resistance, "buckets": dict(sorted_b)}


def check_reversal_signals(bars: list[dict], rsi: float, ma5: float | None,
                          ma10: float | None, ma20: float | None) -> dict:
    """检查反转信号。"""
    cur = bars[-1]["close"]
    closes = [b["close"] for b in bars]

    bottom_signals = []
    top_signals = []

    # 底部信号
    if rsi and rsi < 30:
        bottom_signals.append(f"RSI={rsi:.1f} 真正超卖")
    if len(closes) >= 2:
        last_chg = (closes[-1] - closes[-2]) / closes[-2] * 100
        if last_chg > 2:
            bottom_signals.append(f"出现反弹日 +{last_chg:.2f}%")
    if ma5 and cur > ma5:
        bottom_signals.append(f"价格站上MA5 ${ma5:.2f}")
    if len(bars) >= 2:
        b = bars[-1]
        body = abs(b["close"] - b["open"])
        lower_shadow = min(b["close"], b["open"]) - b["low"]
        if lower_shadow > body * 2 and body > 0:
            bottom_signals.append("长下影线（潜在底部）")

    # 顶部信号
    if rsi and rsi > 70:
        top_signals.append(f"RSI={rsi:.1f} 超买")
    if ma20 and cur > ma20 * 1.20:
        top_signals.append(f"价格距MA20偏离{(cur/ma20-1)*100:.1f}%（>20%）")
    if len(closes) >= 20:
        h20 = max(closes[-20:])
        if cur >= h20:
            top_signals.append("20日区间100%最高位")
    if len(closes) >= 4:
        if all(closes[i] > closes[i - 1] for i in [-3, -2, -1]):
            up3 = (closes[-1] / closes[-4] - 1) * 100
            if up3 > 10:
                top_signals.append(f"连涨3天 +{up3:.1f}%（Day3+追高风险）")
    if len(bars) >= 1:
        b = bars[-1]
        body = abs(b["close"] - b["open"])
        upper_shadow = b["high"] - max(b["close"], b["open"])
        if upper_shadow > body * 2 and body > 0:
            top_signals.append("长上影线（潜在顶部）")

    return {"bottom_signals": bottom_signals, "top_signals": top_signals}


def determine_trend(ma5, ma10, ma20, ma60) -> str:
    if not all([ma5, ma10, ma20]):
        return "数据不足"
    if ma5 > ma10 > ma20:
        if ma60 and ma20 > ma60:
            return "强势多头排列（MA5>MA10>MA20>MA60）"
        return "短期多头排列"
    if ma5 < ma10 < ma20:
        if ma60 and ma20 < ma60:
            return "全面空头排列（MA5<MA10<MA20<MA60）"
        return "短期空头排列"
    if ma5 > ma10 < ma20:
        return "短期反弹中"
    return "均线交缠（震荡）"


def get_vix_context() -> dict:
    """获取VIX市场情绪指标。"""
    try:
        url = "https://query1.finance.yahoo.com/v7/finance/spark?symbols=^VIX&range=1d&interval=5m"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        meta = data["spark"]["result"][0]["response"][0]["meta"]
        vix = meta.get("regularMarketPrice", 0)
        prev = meta.get("previousClose", 0)
        chg = (vix - prev) / prev * 100 if prev else 0

        if vix < 12:
            sentiment = "极度乐观（泡沫警示）"
            level = "⚠"
        elif vix < 15:
            sentiment = "低波动（牛市常态）"
            level = "✓"
        elif vix < 20:
            sentiment = "正常"
            level = "✓"
        elif vix < 25:
            sentiment = "警惕"
            level = "⚠"
        elif vix < 30:
            sentiment = "恐慌初现"
            level = "⚠"
        elif vix < 40:
            sentiment = "显著恐慌"
            level = "🔴"
        else:
            sentiment = "极度恐慌（抄底信号）"
            level = "🟢"

        return {"vix": vix, "chg": chg, "sentiment": sentiment, "level": level}
    except Exception:
        return None


def analyze(symbol: str):
    print(f"{'='*60}")
    print(f"  {symbol} — 标准化技术面分析")
    print(f"{'='*60}\n")

    # 市场情绪（VIX）
    vix_ctx = get_vix_context()
    if vix_ctx:
        print(f"🌡  市场情绪 (VIX)")
        print(f"  VIX: {vix_ctx['vix']:.2f} ({vix_ctx['chg']:+.2f}%) {vix_ctx['level']} {vix_ctx['sentiment']}")
        # VIX对交易的影响
        if vix_ctx['vix'] > 30:
            print(f"  → 恐慌市，优质股可以分批抄底，避免杠杆")
        elif vix_ctx['vix'] > 25:
            print(f"  → 市场紧张，控制仓位，保留现金")
        elif vix_ctx['vix'] > 20:
            print(f"  → 警惕期，新开仓要更严格")
        elif vix_ctx['vix'] < 13:
            print(f"  → 过度乐观，警惕顶部，可考虑减仓")
        else:
            print(f"  → 正常交易环境")
        print()

    try:
        bars = fetch_history(symbol)
    except Exception as e:
        print(f"  ❌ 数据获取失败: {e}")
        return

    closes = [b["close"] for b in bars]
    cur = closes[-1]

    # Step 1: 价格统计
    print(f"📊 价格信息")
    print(f"  现价: ${cur:.2f}")
    if len(bars) >= 2:
        chg = (closes[-1] - closes[-2]) / closes[-2] * 100
        print(f"  今日: {chg:+.2f}%")
    if len(closes) >= 6:
        print(f"  近5日: {(cur/closes[-6]-1)*100:+.2f}%")
    if len(closes) >= 21:
        print(f"  近20日: {(cur/closes[-21]-1)*100:+.2f}%")
    print(f"  6月最高: ${max(closes):.2f}  最低: ${min(closes):.2f}")
    print(f"  距高点: {(cur/max(closes)-1)*100:+.1f}%")

    # Step 2: 均线
    ma5 = calc_ma(closes, 5)
    ma10 = calc_ma(closes, 10)
    ma20 = calc_ma(closes, 20)
    ma60 = calc_ma(closes, 60)
    rsi = calc_rsi(closes)
    atr = calc_atr(bars)
    vol = calc_volatility(closes)

    print(f"\n📈 均线系统")
    for label, m in [("MA5", ma5), ("MA10", ma10), ("MA20", ma20), ("MA60", ma60)]:
        if m:
            pos = "✓上方" if cur > m else "✗下方"
            print(f"  {label:<5} ${m:.2f}  {pos} ({(cur/m-1)*100:+.1f}%)")

    # Step 3: 趋势
    print(f"\n📊 趋势判断: {determine_trend(ma5, ma10, ma20, ma60)}")

    # Step 4: 动量+波动
    print(f"\n⚡ 动量与波动")
    if rsi:
        rsi_tag = "⚠超买" if rsi > 70 else "🟢超卖" if rsi < 30 else \
                  "偏强" if rsi > 60 else "偏弱" if rsi < 40 else "中性"
        print(f"  RSI(14): {rsi:.1f} {rsi_tag}")
    if atr:
        print(f"  ATR(14): ${atr:.2f} ({atr/cur*100:.1f}%) — 单日平均波动")
        print(f"    若继续跌一个ATR: ${cur-atr:.2f}")
        print(f"    若反弹一个ATR: ${cur+atr:.2f}")
    if vol:
        print(f"  20日年化波动率: {vol:.1f}%")

    # Step 5: 区间位置
    if len(closes) >= 20:
        h20 = max(closes[-20:])
        l20 = min(closes[-20:])
        pos = (cur - l20) / (h20 - l20) * 100 if h20 != l20 else 50
        print(f"\n📍 20日区间")
        print(f"  ${l20:.2f} - ${h20:.2f}, 当前位置: {pos:.0f}%")

    # Step 6: 支撑阻力
    sr = find_support_resistance(closes, cur)
    print(f"\n🎯 支撑阻力 (历史成交密集区)")
    if sr["support"]:
        print(f"  支撑: " + " / ".join(f"${p:.2f}" for p in sr["support"]))
    if sr["resistance"]:
        print(f"  阻力: " + " / ".join(f"${p:.2f}" for p in sr["resistance"]))

    # Step 7: 反转信号
    signals = check_reversal_signals(bars, rsi, ma5, ma10, ma20)
    print(f"\n🔍 反转信号检查")
    print(f"  底部信号: {len(signals['bottom_signals'])}/4 满足")
    for s in signals["bottom_signals"]:
        print(f"    ✓ {s}")
    print(f"  顶部信号: {len(signals['top_signals'])}/5 触发")
    for s in signals["top_signals"]:
        print(f"    ⚠ {s}")

    # Step 8: 综合建议
    print(f"\n{'='*60}")
    print(f"  综合判断")
    print(f"{'='*60}")

    bottom_count = len(signals["bottom_signals"])
    top_count = len(signals["top_signals"])

    if top_count >= 2:
        verdict = "❌ 不建议买入 — 顶部信号过多，追高风险大"
        action = "等待回调到 MA10 或 MA20 附近"
    elif bottom_count >= 2:
        verdict = "✅ 可以小仓位试探 — 底部信号开始出现"
        action = f"建议入场: ${cur:.2f}附近，止损${cur*0.92:.2f}（-8%）"
    elif bottom_count == 1 or top_count == 1:
        verdict = "⏸ 观望 — 信号不明确"
        action = "等待更多确认信号"
    else:
        verdict = "⏸ 观望 — 无明确信号"
        action = "等待方向选择"

    print(f"\n  {verdict}")
    print(f"  操作建议: {action}")

    # 关键观察点
    print(f"\n📌 重新评估触发条件:")
    if bottom_count < 2:
        print(f"  • 出现反弹日 (涨>+2%)")
        if ma5:
            print(f"  • 价格站上 MA5 ${ma5:.2f}")
        if rsi and rsi > 30:
            print(f"  • RSI 跌破 30")
    if top_count == 0 and ma5 and cur > ma5:
        print(f"  • 跌破 MA10/MA20")
    if rsi and 50 < rsi < 70:
        print(f"  • RSI 突破 70 → 警惕顶部")

    print()


def main():
    if len(sys.argv) < 2:
        print("用法: python3 tech_analysis.py SYMBOL")
        print("示例: python3 tech_analysis.py PLTR")
        print("示例: python3 tech_analysis.py 2513.HK")
        sys.exit(1)
    analyze(sys.argv[1])


if __name__ == "__main__":
    main()
