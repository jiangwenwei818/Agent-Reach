"""Technical analysis engine — MA, RSI, MACD, Bollinger Bands, volatility."""

import math
from typing import Optional

from fetcher import load_symbol
from config import SYMBOLS


# ── helpers ──────────────────────────────────────────────────────────────────

def closes(records: list[dict]) -> list[float]:
    return [r["close"] for r in records]


def sma(series: list[float], n: int) -> list[Optional[float]]:
    out = [None] * len(series)
    for i in range(n - 1, len(series)):
        out[i] = sum(series[i - n + 1: i + 1]) / n
    return out


def ema(series: list[float], n: int) -> list[Optional[float]]:
    out = [None] * len(series)
    k = 2 / (n + 1)
    for i, v in enumerate(series):
        if i == 0:
            out[i] = v
        else:
            prev = out[i - 1] if out[i - 1] is not None else v
            out[i] = v * k + prev * (1 - k)
    return out


def rsi(series: list[float], n: int = 14) -> list[Optional[float]]:
    out = [None] * len(series)
    if len(series) < n + 1:
        return out
    gains, losses = [], []
    for i in range(1, len(series)):
        delta = series[i] - series[i - 1]
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain = sum(gains[:n]) / n
    avg_loss = sum(losses[:n]) / n
    for i in range(n, len(series)):
        if avg_loss == 0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100 - 100 / (1 + rs)
        if i < len(series) - 1:
            avg_gain = (avg_gain * (n - 1) + gains[i]) / n
            avg_loss = (avg_loss * (n - 1) + losses[i]) / n
    return out


def macd(series: list[float], fast=12, slow=26, signal=9):
    e_fast = ema(series, fast)
    e_slow = ema(series, slow)
    macd_line = [
        (f - s) if f is not None and s is not None else None
        for f, s in zip(e_fast, e_slow)
    ]
    valid = [v for v in macd_line if v is not None]
    signal_line = [None] * len(macd_line)
    start = next((i for i, v in enumerate(macd_line) if v is not None), None)
    if start is not None:
        sig = ema(valid, signal)
        for j, i in enumerate(range(start, len(macd_line))):
            signal_line[i] = sig[j]
    histogram = [
        (m - s) if m is not None and s is not None else None
        for m, s in zip(macd_line, signal_line)
    ]
    return macd_line, signal_line, histogram


def bollinger(series: list[float], n: int = 20, k: float = 2.0):
    mid = sma(series, n)
    upper, lower = [None] * len(series), [None] * len(series)
    for i in range(n - 1, len(series)):
        window = series[i - n + 1: i + 1]
        std = math.sqrt(sum((x - mid[i]) ** 2 for x in window) / n)
        upper[i] = mid[i] + k * std
        lower[i] = mid[i] - k * std
    return upper, mid, lower


def annualized_volatility(series: list[float], n: int = 20) -> Optional[float]:
    if len(series) < n + 1:
        return None
    log_returns = [math.log(series[i] / series[i - 1]) for i in range(len(series) - n, len(series))]
    mean = sum(log_returns) / len(log_returns)
    variance = sum((r - mean) ** 2 for r in log_returns) / (len(log_returns) - 1)
    return math.sqrt(variance * 252) * 100  # annualized %


# ── main analysis ─────────────────────────────────────────────────────────────

def analyze_symbol(ticker: str) -> dict:
    records = load_symbol(ticker)
    if not records:
        return {"ticker": ticker, "error": "no data"}
    cs = closes(records)
    last = cs[-1]
    prev = cs[-2] if len(cs) > 1 else last
    pct_change = (last - prev) / prev * 100

    ma20 = sma(cs, 20)[-1]
    ma50 = sma(cs, 50)[-1]
    ma200 = sma(cs, 200)[-1]

    rsi14 = rsi(cs, 14)[-1]
    macd_l, sig_l, hist = macd(cs)
    macd_val = macd_l[-1]
    sig_val = sig_l[-1]
    hist_val = hist[-1]

    bb_up, bb_mid, bb_lo = bollinger(cs, 20)
    vol = annualized_volatility(cs, 20)

    # Signals
    signals = []
    if rsi14 is not None:
        if rsi14 > 70:
            signals.append("RSI超买(>70)")
        elif rsi14 < 30:
            signals.append("RSI超卖(<30)")
    if ma20 and ma50:
        if ma20 > ma50 and cs[-2] < sma(cs, 50)[-2 if len(cs) > 2 else -1]:
            signals.append("MA20上穿MA50")
        elif ma20 < ma50:
            signals.append("MA20下穿MA50")
    if hist_val is not None and len([h for h in hist if h is not None]) > 1:
        prev_hist = next((h for h in reversed(hist[:-1]) if h is not None), None)
        if prev_hist is not None:
            if hist_val > 0 and prev_hist <= 0:
                signals.append("MACD金叉")
            elif hist_val < 0 and prev_hist >= 0:
                signals.append("MACD死叉")
    if bb_up[-1] and bb_lo[-1]:
        if last > bb_up[-1]:
            signals.append("突破布林上轨")
        elif last < bb_lo[-1]:
            signals.append("跌破布林下轨")

    trend = "上涨" if last > (ma50 or last) else "下跌"
    if ma50 and abs(last - ma50) / ma50 < 0.02:
        trend = "震荡"

    return {
        "ticker": ticker,
        "name": SYMBOLS.get(ticker, {}).get("name", ticker),
        "last_close": round(last, 4),
        "pct_change_1d": round(pct_change, 2),
        "ma20": round(ma20, 4) if ma20 else None,
        "ma50": round(ma50, 4) if ma50 else None,
        "ma200": round(ma200, 4) if ma200 else None,
        "rsi14": round(rsi14, 2) if rsi14 else None,
        "macd": round(macd_val, 4) if macd_val else None,
        "macd_signal": round(sig_val, 4) if sig_val else None,
        "macd_hist": round(hist_val, 4) if hist_val else None,
        "bb_upper": round(bb_up[-1], 4) if bb_up[-1] else None,
        "bb_lower": round(bb_lo[-1], 4) if bb_lo[-1] else None,
        "volatility_ann_pct": round(vol, 2) if vol else None,
        "trend": trend,
        "signals": signals,
    }


def analyze_all() -> dict:
    results = {}
    for ticker in SYMBOLS:
        print(f"  Analyzing {ticker} ...")
        results[ticker] = analyze_symbol(ticker)
    return results
