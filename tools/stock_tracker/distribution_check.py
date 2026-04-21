#!/usr/bin/env python3
"""派发结束评估 — 7 信号日线级综合打分.

判断高位震荡股是否处于"主力派发"的哪个阶段:
  0-1 信号: 派发活跃期 (不建仓)
  2-3 信号: 初步迹象 (观察)
  4-5 信号: 派发末端 (轻仓试探)
  6-7 信号: 派发基本结束 (考虑建仓)

用法:
    python3 distribution_check.py                      评估默认标的
    python3 distribution_check.py 0100.HK 2513.HK      评估指定标的
"""

from __future__ import annotations

import csv
import json
import sys
import urllib.request
from pathlib import Path

DEFAULT_SYMBOLS = ["0100.HK", "2513.HK"]
DATA_DIR = Path(__file__).parent / "data"
CSV_PATH = DATA_DIR / "daily.csv"


def _load_from_csv(sym: str, days: int) -> list[dict] | None:
    """从本地 daily.csv 读日线数据(优先)."""
    if not CSV_PATH.exists():
        return None
    bars = []
    with CSV_PATH.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("symbol") != sym:
                continue
            try:
                bars.append({
                    "date": row["date"],
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": int(float(row["volume"] or 0)),
                })
            except (ValueError, KeyError):
                continue
    bars.sort(key=lambda b: b["date"])
    return bars[-days:] if bars else None


def _fetch_from_yahoo(sym: str, days: int) -> list[dict] | None:
    """Yahoo 兜底(新股 CSV 可能没数据时)."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?interval=1d&range={days}d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
        result = data["chart"]["result"][0]
        ts = result.get("timestamp", [])
        q = result["indicators"]["quote"][0]
        bars = []
        for i, t in enumerate(ts):
            o, h, l, c, v = (q["open"][i], q["high"][i], q["low"][i],
                             q["close"][i], q["volume"][i])
            if None in (o, h, l, c):
                continue
            bars.append({"open": o, "high": h, "low": l, "close": c,
                         "volume": v or 0})
        return bars
    except Exception as e:
        print(f"[!] {sym} Yahoo fallback: {e}")
        return None


def fetch_daily_bars(sym: str, days: int = 30) -> list[dict] | None:
    """优先读本地 CSV,没有则 Yahoo 兜底."""
    bars = _load_from_csv(sym, days)
    if bars and len(bars) >= 10:
        return bars
    return _fetch_from_yahoo(sym, days)


def rsi(closes: list[float], period: int = 14) -> float | None:
    """标准 RSI."""
    if len(closes) < period + 1:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains += diff
        else:
            losses -= diff
    avg_gain = gains / period
    avg_loss = losses / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gain = diff if diff > 0 else 0
        loss = -diff if diff < 0 else 0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def evaluate(sym: str, name: str) -> dict | None:
    bars = fetch_daily_bars(sym, days=30)
    if not bars or len(bars) < 15:
        return None

    today = bars[-1]
    yest = bars[-2] if len(bars) >= 2 else None
    recent_5 = bars[-5:]

    signals = []
    details = []

    # 1. 量能萎缩: 今日量 < 近5日均量 * 60%
    vol_5ma = sum(b["volume"] for b in recent_5) / 5
    if vol_5ma > 0 and today["volume"] < vol_5ma * 0.6:
        signals.append("量能萎缩")
        details.append(f"今量{today['volume']/1e6:.1f}M vs 5日均"
                      f"{vol_5ma/1e6:.1f}M ({today['volume']/vol_5ma*100:.0f}%)")

    # 2. 长下影: 下影 > 实体 * 1.5
    body = abs(today["close"] - today["open"])
    lower_shadow = min(today["open"], today["close"]) - today["low"]
    if body > 0 and lower_shadow > body * 1.5:
        signals.append("长下影")
        details.append(f"影{lower_shadow:.2f}/实体{body:.2f}="
                      f"{lower_shadow/body:.1f}x")

    # 3. 跌幅收敛: 今日阴线 & |今日跌幅| < |昨日跌幅| * 0.5
    if yest:
        today_chg = (today["close"] - today["open"]) / today["open"] * 100
        yest_chg = (yest["close"] - yest["open"]) / yest["open"] * 100
        if today_chg < 0 and yest_chg < 0 and abs(today_chg) < abs(yest_chg) * 0.5:
            signals.append("跌幅收敛")
            details.append(f"昨{yest_chg:.1f}% → 今{today_chg:.1f}%")

    # 4. 支撑反复测试: 近5日低点极差 < 2%
    lows = [b["low"] for b in recent_5]
    low_min = min(lows)
    low_spread = (max(lows) - low_min) / low_min * 100 if low_min > 0 else 99
    if low_spread < 2.0:
        signals.append("支撑反复测试")
        details.append(f"5日低点极差{low_spread:.2f}%")

    # 5. RSI 底背离: 今日创近10日新低但 RSI 不创新低
    recent_10 = bars[-10:]
    closes_10 = [b["close"] for b in recent_10]
    if today["close"] == min(closes_10):
        rsi_today = rsi([b["close"] for b in bars[-20:]])
        # 前期最低收盘日的 RSI
        prev_low_idx = min(range(len(recent_10) - 1),
                          key=lambda i: recent_10[i]["close"])
        prev_low_day_bars = bars[:len(bars) - (len(recent_10) - 1 - prev_low_idx)]
        if len(prev_low_day_bars) >= 15:
            rsi_prev = rsi([b["close"] for b in prev_low_day_bars[-20:]])
            if rsi_today and rsi_prev and rsi_today > rsi_prev + 3:
                signals.append("RSI底背离")
                details.append(f"价新低/RSI {rsi_prev:.0f}→{rsi_today:.0f}")

    # 6. 一日反转: 低开高走 + 收盘>开盘 + 量 > 5日均量
    if (yest and today["open"] < yest["close"]
            and today["close"] > today["open"]
            and vol_5ma > 0 and today["volume"] > vol_5ma):
        signals.append("一日反转")
        details.append(f"低开${today['open']:.1f}→收${today['close']:.1f}+放量")

    # 7. 突破下降趋势线: 今日收盘 > 近5日最高价 & 放量
    high_5 = max(b["high"] for b in bars[-6:-1])  # 不含今日
    if (today["close"] > high_5 and vol_5ma > 0
            and today["volume"] > vol_5ma * 1.2):
        signals.append("突破趋势线")
        details.append(f"收${today['close']:.1f} > 5日高${high_5:.1f}")

    # 评级
    n = len(signals)
    if n <= 1:
        rating = "🔴 派发活跃期"
    elif n <= 3:
        rating = "🟡 初步迹象"
    elif n <= 5:
        rating = "🟢 派发末端"
    else:
        rating = "✅ 派发基本结束"

    return {
        "sym": sym,
        "name": name,
        "close": today["close"],
        "signals": signals,
        "details": details,
        "count": n,
        "rating": rating,
    }


def format_report(results: list[dict]) -> str:
    lines = ["# 派发结束评估报告", ""]
    for r in results:
        lines.append(f"## {r['name']} ({r['sym']}) @ ${r['close']:.2f}")
        lines.append(f"**{r['rating']}** — {r['count']}/7 信号")
        lines.append("")
        if r["signals"]:
            for sig, det in zip(r["signals"], r["details"]):
                lines.append(f"- ✓ **{sig}**: {det}")
        else:
            lines.append("- (未触发任何信号)")
        lines.append("")

        # 触发未触发对比
        all_signals = ["量能萎缩", "长下影", "跌幅收敛", "支撑反复测试",
                       "RSI底背离", "一日反转", "突破趋势线"]
        missing = [s for s in all_signals if s not in r["signals"]]
        if missing:
            lines.append(f"**缺失信号**: {', '.join(missing)}")
        lines.append("")

        # 建议
        if r["count"] <= 1:
            lines.append("**建议**: 派发刚开始,不建仓。等待 2+ 信号出现。")
        elif r["count"] <= 3:
            lines.append("**建议**: 观察中,不主动建仓。等 4+ 信号再试探。")
        elif r["count"] <= 5:
            lines.append("**建议**: 可轻仓(30-50%)试探性建仓,留弹药应对二次探底。")
        else:
            lines.append("**建议**: 派发基本结束,可考虑建仓。")
        lines.append("")
    return "\n".join(lines)


def main():
    # 加载 watchlist
    wl_path = DATA_DIR / "watchlist.json"
    names = json.load(wl_path.open(encoding="utf-8")) if wl_path.exists() else {}

    syms = sys.argv[1:] if len(sys.argv) > 1 else DEFAULT_SYMBOLS
    results = []
    for sym in syms:
        name = names.get(sym, sym)
        r = evaluate(sym, name)
        if r:
            results.append(r)

    if results:
        print(format_report(results))


if __name__ == "__main__":
    main()
