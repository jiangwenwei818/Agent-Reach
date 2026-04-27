"""Strategy backtester — 6 strategies on historical data."""

import math
from typing import Optional
from fetcher import load_symbol
from analyzer import closes, sma, ema, rsi, macd, bollinger


# ── portfolio simulator ───────────────────────────────────────────────────────

def simulate(signals: list[int], prices: list[float],
             initial_capital: float = 100_000.0) -> dict:
    """
    signals: +1 long, -1 short/exit, 0 hold
    Returns performance metrics.
    """
    capital = initial_capital
    position = 0      # shares held
    entry_price = 0.0
    trades = []
    equity = [capital]

    for i in range(1, len(prices)):
        sig = signals[i - 1]
        price = prices[i]

        if sig == 1 and position == 0:
            position = capital / price
            entry_price = price
        elif sig == -1 and position > 0:
            pnl = position * (price - entry_price)
            capital += pnl
            trades.append(pnl)
            position = 0
        equity.append(capital + position * price)

    # Close open position at end
    if position > 0:
        pnl = position * (prices[-1] - entry_price)
        capital += pnl
        trades.append(pnl)
        equity[-1] = capital

    total_return = (capital - initial_capital) / initial_capital * 100
    wins = sum(1 for t in trades if t > 0)
    win_rate = wins / len(trades) * 100 if trades else 0

    # Max drawdown
    peak = equity[0]
    max_dd = 0.0
    for v in equity:
        if v > peak:
            peak = v
        dd = (peak - v) / peak
        if dd > max_dd:
            max_dd = dd

    # Annualized return (assume ~252 trading days per year)
    n_years = len(prices) / 252
    ann_return = ((capital / initial_capital) ** (1 / n_years) - 1) * 100 if n_years > 0 else 0

    # Sharpe (rough, assuming 0% risk-free)
    daily_ret = [
        (equity[i] - equity[i - 1]) / equity[i - 1]
        for i in range(1, len(equity))
    ]
    if len(daily_ret) > 1:
        mean_dr = sum(daily_ret) / len(daily_ret)
        std_dr = math.sqrt(sum((r - mean_dr) ** 2 for r in daily_ret) / (len(daily_ret) - 1))
        sharpe = (mean_dr / std_dr * math.sqrt(252)) if std_dr > 0 else 0.0
    else:
        sharpe = 0.0

    return {
        "total_return_pct": round(total_return, 2),
        "ann_return_pct": round(ann_return, 2),
        "max_drawdown_pct": round(max_dd * 100, 2),
        "sharpe": round(sharpe, 3),
        "num_trades": len(trades),
        "win_rate_pct": round(win_rate, 2),
        "final_capital": round(capital, 2),
    }


# ── strategies ────────────────────────────────────────────────────────────────

def strategy_oil_airline_hedge() -> dict:
    """Oil-Airline hedge: short airline when oil rises, long when oil falls."""
    oil = load_symbol("CL=F")
    airline = load_symbol("600115.SS")
    if not oil or not airline:
        return {"error": "missing data for CL=F or 600115.SS"}

    # Align dates
    oil_map = {r["date"]: r["close"] for r in oil}
    air_map = {r["date"]: r["close"] for r in airline}
    dates = sorted(set(oil_map) & set(air_map))
    if len(dates) < 30:
        return {"error": "insufficient overlapping dates"}

    oil_p = [oil_map[d] for d in dates]
    air_p = [air_map[d] for d in dates]

    # Signal: when oil 5-day return < -3%, go long airline (expect bounce)
    signals = [0] * len(dates)
    position = 0
    for i in range(5, len(dates)):
        oil_ret = (oil_p[i] - oil_p[i - 5]) / oil_p[i - 5]
        if oil_ret < -0.03 and position == 0:
            signals[i] = 1
            position = 1
        elif oil_ret > 0.02 and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, air_p)
    result["strategy"] = "oil_airline_hedge"
    result["description"] = "油价-航空对冲：油价大跌时买入航空股"
    return result


def strategy_oil_momentum() -> dict:
    """Oil momentum breakout: buy when price > 20-day high."""
    oil = load_symbol("CL=F")
    if not oil:
        return {"error": "missing data for CL=F"}
    prices = closes(oil)
    n = 20
    signals = [0] * len(prices)
    position = 0
    for i in range(n, len(prices)):
        rolling_high = max(prices[i - n: i])
        rolling_low = min(prices[i - n: i])
        if prices[i] > rolling_high and position == 0:
            signals[i] = 1
            position = 1
        elif prices[i] < rolling_low and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, prices)
    result["strategy"] = "oil_momentum"
    result["description"] = "原油动量突破：突破20日高点买入"
    return result


def strategy_rsi_mean_reversion() -> dict:
    """RSI mean reversion on Gold: buy oversold, sell overbought."""
    gold = load_symbol("GC=F")
    if not gold:
        return {"error": "missing data for GC=F"}
    prices = closes(gold)
    rsi_vals = rsi(prices, 14)
    signals = [0] * len(prices)
    position = 0
    for i in range(len(prices)):
        r = rsi_vals[i]
        if r is None:
            continue
        if r < 30 and position == 0:
            signals[i] = 1
            position = 1
        elif r > 70 and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, prices)
    result["strategy"] = "rsi_mean_reversion"
    result["description"] = "RSI均值回归：黄金RSI<30买入，>70卖出"
    return result


def strategy_macd_trend() -> dict:
    """MACD trend following on CNOOC HK."""
    cnooc = load_symbol("0883.HK")
    if not cnooc:
        return {"error": "missing data for 0883.HK"}
    prices = closes(cnooc)
    _, _, hist = macd(prices)
    signals = [0] * len(prices)
    position = 0
    for i in range(1, len(prices)):
        h = hist[i]
        h_prev = hist[i - 1]
        if h is None or h_prev is None:
            continue
        if h > 0 and h_prev <= 0 and position == 0:
            signals[i] = 1
            position = 1
        elif h < 0 and h_prev >= 0 and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, prices)
    result["strategy"] = "macd_trend"
    result["description"] = "MACD趋势跟踪：中国海油MACD金叉买入"
    return result


def strategy_bollinger_mean_reversion() -> dict:
    """Bollinger band mean reversion on NVDA."""
    nvda = load_symbol("NVDA")
    if not nvda:
        return {"error": "missing data for NVDA"}
    prices = closes(nvda)
    bb_up, bb_mid, bb_lo = bollinger(prices, 20)
    signals = [0] * len(prices)
    position = 0
    for i in range(len(prices)):
        if bb_up[i] is None or bb_lo[i] is None:
            continue
        if prices[i] < bb_lo[i] and position == 0:
            signals[i] = 1
            position = 1
        elif prices[i] > bb_mid[i] and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, prices)
    result["strategy"] = "bollinger_mean_reversion"
    result["description"] = "布林带均值回归：NVDA跌破下轨买入"
    return result


def strategy_gold_safe_haven() -> dict:
    """Gold safe haven: buy gold when S&P equivalent (BIDU) drops sharply."""
    gold = load_symbol("GC=F")
    bidu = load_symbol("BIDU")
    if not gold or not bidu:
        return {"error": "missing data for GC=F or BIDU"}

    gold_map = {r["date"]: r["close"] for r in gold}
    bidu_map = {r["date"]: r["close"] for r in bidu}
    dates = sorted(set(gold_map) & set(bidu_map))
    if len(dates) < 10:
        return {"error": "insufficient overlapping dates"}

    gold_p = [gold_map[d] for d in dates]
    bidu_p = [bidu_map[d] for d in dates]

    signals = [0] * len(dates)
    position = 0
    for i in range(3, len(dates)):
        bidu_ret = (bidu_p[i] - bidu_p[i - 3]) / bidu_p[i - 3]
        if bidu_ret < -0.05 and position == 0:
            signals[i] = 1
            position = 1
        elif bidu_ret > 0.03 and position == 1:
            signals[i] = -1
            position = 0

    result = simulate(signals, gold_p)
    result["strategy"] = "gold_safe_haven"
    result["description"] = "黄金避险联动：科技股大跌时买入黄金"
    return result


# ── runner ────────────────────────────────────────────────────────────────────

STRATEGY_MAP = {
    "oil_airline_hedge":       strategy_oil_airline_hedge,
    "oil_momentum":            strategy_oil_momentum,
    "rsi_mean_reversion":      strategy_rsi_mean_reversion,
    "macd_trend":              strategy_macd_trend,
    "bollinger_mean_reversion": strategy_bollinger_mean_reversion,
    "gold_safe_haven":         strategy_gold_safe_haven,
}


def run_strategy(name: str) -> dict:
    fn = STRATEGY_MAP.get(name)
    if fn is None:
        return {"error": f"unknown strategy: {name}"}
    return fn()


def run_all() -> dict:
    results = {}
    for name, fn in STRATEGY_MAP.items():
        print(f"  Running strategy: {name} ...")
        results[name] = fn()
    return results
