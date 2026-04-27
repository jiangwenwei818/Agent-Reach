#!/usr/bin/env python3
"""关键信号观察 — 带量价结构判断的组合信号.

专门盯以下信号：
- 黄金价格跳空幅度（影响3081入场时机）
- WTI原油是否破$100/$105/$110
- 智谱是否跌到870以下
- MiniMax GLM-5V 企稳三信号（价格触发 + 30min 未破新低 + 缩量/长下影）
- 腾讯 V 底 $486-488 复测企稳（同样三条件）
- 纳斯达克/港股大盘方向

企稳三信号量化定义（check_stabilization_signals）：
1. 日内至少 1 根 5m K 线 low 落入触发区间
2. 触发 K 线后 ≥ 6 根（30分钟）未创新低
3. 缩量（最近 30min 量 < 早盘 30min × 60%） 或 长下影（下影 > 实体）
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import alert


def fetch_price(sym: str) -> dict | None:
    url = f"https://query1.finance.yahoo.com/v7/finance/spark?symbols={sym}&range=1d&interval=5m"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        meta = data["spark"]["result"][0]["response"][0]["meta"]
        p = meta.get("regularMarketPrice", 0)
        prev = meta.get("previousClose", 0)
        if p and prev:
            return {
                "price": p, "prev": prev,
                "high": meta.get("regularMarketDayHigh", 0),
                "low": meta.get("regularMarketDayLow", 0),
                "change_pct": (p - prev) / prev * 100,
            }
    except Exception:
        pass
    return None


def fetch_5m_bars(sym: str) -> list[dict] | None:
    """拉取当日 5 分钟 K 线 OHLCV 序列。"""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=5m&range=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        result = data["chart"]["result"][0]
        ts_list = result.get("timestamp", [])
        q = result["indicators"]["quote"][0]
        bars = []
        for i, ts in enumerate(ts_list):
            o = q["open"][i]
            h = q["high"][i]
            l = q["low"][i]
            c = q["close"][i]
            v = q["volume"][i]
            if None in (o, h, l, c):
                continue
            bars.append({"ts": ts, "open": o, "high": h, "low": l, "close": c,
                         "volume": v or 0})
        return bars
    except Exception as e:
        print(f"[signal] 拉 {sym} 5m K 线失败: {e}")
        return None


def check_stabilization_signals(sym: str, touch_low: float, touch_high: float,
                                 label: str) -> str | None:
    """
    GLM-5V 企稳三信号 — 用于低位加仓决策（量化落地版）。

    三条件（必须全部满足）：
    1. 日内至少一根 K 线的 low 落入 [touch_low, touch_high] 触发区
    2. 触发 K 线后至少 6 根 5m K 线（30分钟）未创新低
    3. 以下二选一成立（量价企稳）：
       a) 最近 6 根 K 线的成交量 < 早盘前 6 根 K 线的 60%（缩量）
       b) 最近一根 K 线下影线 > 实体（锤子线/长下影）
    """
    bars = fetch_5m_bars(sym)
    if not bars or len(bars) < 12:
        return None

    # 条件 1: 找到首次进入触发区的 K 线索引
    touch_idx = None
    for i, b in enumerate(bars):
        if touch_low <= b["low"] <= touch_high:
            touch_idx = i
            break
    if touch_idx is None:
        return None

    touch_bar_low = bars[touch_idx]["low"]

    # 条件 2: 触发后 30 分钟（≥6 根）未破新低
    after = bars[touch_idx + 1:]
    if len(after) < 6:
        return None  # 触发后 30 分钟还没走完，信号未成熟

    lowest_after = min(b["low"] for b in after)
    no_new_low = lowest_after >= touch_bar_low

    if not no_new_low:
        return None

    # 条件 3a: 缩量
    early_vol = sum(b["volume"] for b in bars[:6])
    recent_vol = sum(b["volume"] for b in bars[-6:])
    vol_shrunk = early_vol > 0 and recent_vol < early_vol * 0.6

    # 条件 3b: 下影线 > 实体
    last = bars[-1]
    body = abs(last["close"] - last["open"])
    lower_shadow = min(last["open"], last["close"]) - last["low"]
    hammer = body > 0 and lower_shadow > body

    if not (vol_shrunk or hammer):
        return None

    # 三条件全满足
    reasons = []
    if vol_shrunk:
        reasons.append(f"缩量({recent_vol/early_vol*100:.0f}%早盘)")
    if hammer:
        reasons.append(f"长下影(影{lower_shadow:.2f}/实体{body:.2f})")

    return (f"🎯 {label} 企稳三信号确认 @ ${bars[-1]['close']:.2f} "
            f"(触发低 ${touch_bar_low:.2f}/30min未破新低/{'+'.join(reasons)})")


def check_signals():
    """检查关键信号，返回告警列表。"""
    alerts = []

    # 1. 黄金信号 — 建仓决策
    gold = fetch_price("GC=F")
    gold_etf = fetch_price("3081.HK")
    if gold:
        if gold["change_pct"] > 3:
            alerts.append(f"🟡 黄金跳涨 +{gold['change_pct']:.2f}% @${gold['price']:.1f} — 3081等回调再买")
        elif gold["change_pct"] > 1:
            alerts.append(f"🟢 黄金上涨 +{gold['change_pct']:.2f}% @${gold['price']:.1f} — 可分批买入3081")
        elif gold["change_pct"] < -1:
            alerts.append(f"🔴 黄金回落 {gold['change_pct']:.2f}% @${gold['price']:.1f} — 好价格，可买入")

    if gold_etf and gold_etf["change_pct"] > 2:
        alerts.append(f"⚡ 3081跳空 +{gold_etf['change_pct']:.2f}% @${gold_etf['price']:.2f} — 等回调")

    # 2. 原油信号 — 地缘风险确认
    oil = fetch_price("CL=F")
    if oil:
        if oil["price"] > 105:
            alerts.append(f"🛢 WTI破$105 @${oil['price']:.2f} ({oil['change_pct']:+.2f}%) — 停火崩塌确认")
        elif oil["price"] > 100:
            alerts.append(f"🛢 WTI破$100 @${oil['price']:.2f} ({oil['change_pct']:+.2f}%) — 地缘风险升温")
        elif oil["price"] < 90:
            alerts.append(f"🛢 WTI跌破$90 @${oil['price']:.2f} — 谈判可能重启")

    # 3. 智谱入场机会
    zhipu = fetch_price("2513.HK")
    if zhipu:
        if zhipu["price"] < 870:
            alerts.append(f"🎯 智谱跌破870 @{zhipu['price']:.1f} — 接近入场区，观察企稳信号")
        elif zhipu["price"] < 900:
            alerts.append(f"🎯 智谱{zhipu['price']:.1f} — 接近870-900入场区")

    # 4. MiniMax — GLM-5V 企稳三信号（分层加仓触发）
    minimax = fetch_price("0100.HK")
    if minimax:
        # 第一层：$935-944 基准加仓区（GLM 55% 概率）
        sig_1 = check_stabilization_signals("0100.HK", 935, 944,
                                             "MiniMax[基准加仓区] 1手(20股)")
        # 第二层：$925-934 深度加仓区（GLM 30% 概率）
        sig_2 = check_stabilization_signals("0100.HK", 925, 934,
                                             "MiniMax[深度加仓区] 2手(40股)")
        if sig_2:
            alerts.append(sig_2)
        elif sig_1:
            alerts.append(sig_1)
        elif minimax["price"] < 920:
            alerts.append(f"⚠ MiniMax跌破$920 @${minimax['price']:.2f} "
                         f"— GLM 中期止损线,不加仓")

    # 5. 腾讯 — V 底 $486-488 复测企稳信号（GLM 确认支撑）
    tencent = fetch_price("0700.HK")
    if tencent:
        sig = check_stabilization_signals("0700.HK", 486, 491,
                                           "腾讯[V底复测] 1手(100股)")
        if sig:
            alerts.append(sig)

    # 5. 大盘方向
    nasdaq = fetch_price("^IXIC")
    hsi = fetch_price("^HSI")
    if nasdaq and nasdaq["change_pct"] < -1.5:
        alerts.append(f"📉 纳斯达克暴跌 {nasdaq['change_pct']:+.2f}% — 风险偏好下降")
    if hsi and hsi["change_pct"] < -1.5:
        alerts.append(f"📉 恒指暴跌 {hsi['change_pct']:+.2f}% — 港股恐慌")

    return alerts


def run():
    now = datetime.now().strftime("%H:%M")
    print(f"[{now}] 信号观察")

    alerts = check_signals()

    if alerts:
        print(f"  触发 {len(alerts)} 个信号:")
        for a in alerts:
            print(f"    {a}")

        title = f"🔔 交易信号 ({now})"
        content = "\n".join(alerts)
        alert.send_alert(title, content)
    else:
        print("  无触发信号")


if __name__ == "__main__":
    run()
