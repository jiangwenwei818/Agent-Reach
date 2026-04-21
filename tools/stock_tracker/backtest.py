#!/usr/bin/env python3
"""stock-tracker backtest — 策略回测引擎。

支持单资产和跨资产策略回测，从现有 daily.csv 读取数据。

用法（作为模块）:
    python3 -m backtest list                  列出所有策略
    python3 -m backtest run oil_airline       运行指定策略
    python3 -m backtest run all               运行所有策略
    python3 -m backtest run oil_airline --param threshold=105
"""

from __future__ import annotations

import csv
import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# ------------------------------------------------------------------ #
# 数据加载
# ------------------------------------------------------------------ #

DATA_DIR = Path(__file__).parent / "data"
CSV_PATH = DATA_DIR / "daily.csv"


@dataclass
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int = 0


def load_bars(symbol: str) -> list[Bar]:
    """从 CSV 加载指定标的的日线数据。"""
    if not CSV_PATH.exists():
        print("暂无数据，请先运行: stock-tracker fetch --init")
        sys.exit(1)

    bars: list[Bar] = []
    seen: dict[str, Bar] = {}
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["symbol"] != symbol:
                continue
            try:
                bar = Bar(
                    date=row["date"],
                    open=float(row["open"]) if row["open"] else 0.0,
                    high=float(row["high"]) if row["high"] else 0.0,
                    low=float(row["low"]) if row["low"] else 0.0,
                    close=float(row["close"]) if row["close"] else 0.0,
                    volume=int(row["volume"]) if row["volume"] else 0,
                )
                seen[bar.date] = bar
            except (ValueError, KeyError):
                continue

    bars = sorted(seen.values(), key=lambda b: b.date)
    return bars


def load_multi_bars(symbols: list[str]) -> dict[str, list[Bar]]:
    """批量加载多个标的，返回 {symbol: [Bar, ...]}。"""
    return {sym: load_bars(sym) for sym in symbols}


def align_dates(*bar_lists: list[Bar]) -> list[str]:
    """取多组 bars 的交集日期。"""
    if not bar_lists:
        return []
    sets = [set(b.date for b in bars) for bars in bar_lists]
    common = sets[0]
    for s in sets[1:]:
        common &= s
    return sorted(common)


def bars_to_dict(bars: list[Bar]) -> dict[str, Bar]:
    """{date: Bar} 方便查找。"""
    return {b.date: b for b in bars}


# ------------------------------------------------------------------ #
# 交易记录 & 统计
# ------------------------------------------------------------------ #

@dataclass
class Trade:
    symbol: str
    direction: str  # "long" / "short"
    entry_date: str
    entry_price: float
    exit_date: str = ""
    exit_price: float = 0.0
    size: float = 1.0
    pnl: float = 0.0
    pnl_pct: float = 0.0

    def close(self, exit_date: str, exit_price: float):
        self.exit_date = exit_date
        self.exit_price = exit_price
        if self.direction == "long":
            self.pnl_pct = (exit_price - self.entry_price) / self.entry_price * 100
        else:
            self.pnl_pct = (self.entry_price - exit_price) / self.entry_price * 100
        self.pnl = self.pnl_pct * self.size


@dataclass
class BacktestResult:
    strategy_name: str
    params: dict = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[tuple[str, float]] = field(default_factory=list)

    @property
    def total_trades(self) -> int:
        return len([t for t in self.trades if t.exit_date])

    @property
    def win_trades(self) -> int:
        return len([t for t in self.trades if t.exit_date and t.pnl_pct > 0])

    @property
    def lose_trades(self) -> int:
        return len([t for t in self.trades if t.exit_date and t.pnl_pct <= 0])

    @property
    def win_rate(self) -> float:
        return (self.win_trades / self.total_trades * 100) if self.total_trades else 0.0

    @property
    def total_return(self) -> float:
        if not self.equity_curve:
            return 0.0
        return self.equity_curve[-1][1] - 100.0

    @property
    def max_drawdown(self) -> float:
        if not self.equity_curve:
            return 0.0
        peak = 0.0
        max_dd = 0.0
        for _, equity in self.equity_curve:
            peak = max(peak, equity)
            dd = (peak - equity) / peak * 100
            max_dd = max(max_dd, dd)
        return max_dd

    @property
    def sharpe_ratio(self) -> float:
        if len(self.equity_curve) < 2:
            return 0.0
        returns = []
        for i in range(1, len(self.equity_curve)):
            prev = self.equity_curve[i - 1][1]
            cur = self.equity_curve[i][1]
            if prev > 0:
                returns.append((cur - prev) / prev)
        if not returns:
            return 0.0
        avg = sum(returns) / len(returns)
        var = sum((r - avg) ** 2 for r in returns) / len(returns)
        std = var ** 0.5
        if std == 0:
            return 0.0
        return round((avg / std) * (252 ** 0.5), 2)

    @property
    def avg_win(self) -> float:
        wins = [t.pnl_pct for t in self.trades if t.exit_date and t.pnl_pct > 0]
        return sum(wins) / len(wins) if wins else 0.0

    @property
    def avg_loss(self) -> float:
        losses = [t.pnl_pct for t in self.trades if t.exit_date and t.pnl_pct <= 0]
        return sum(losses) / len(losses) if losses else 0.0

    @property
    def profit_factor(self) -> float:
        gross_win = sum(t.pnl_pct for t in self.trades if t.exit_date and t.pnl_pct > 0)
        gross_loss = abs(sum(t.pnl_pct for t in self.trades if t.exit_date and t.pnl_pct < 0))
        return round(gross_win / gross_loss, 2) if gross_loss > 0 else float("inf")

    def print_report(self):
        print(f"\n{'='*60}")
        print(f"  策略: {self.strategy_name}")
        if self.params:
            print(f"  参数: {self.params}")
        print(f"{'='*60}")
        print(f"  总收益:     {self.total_return:+.2f}%")
        print(f"  最大回撤:   {self.max_drawdown:.2f}%")
        print(f"  夏普比率:   {self.sharpe_ratio}")
        print(f"  盈亏比:     {self.profit_factor}")
        print(f"  总交易次数: {self.total_trades}")
        print(f"  胜率:       {self.win_rate:.1f}%  ({self.win_trades}胜 / {self.lose_trades}负)")
        print(f"  平均盈利:   {self.avg_win:+.2f}%")
        print(f"  平均亏损:   {self.avg_loss:+.2f}%")

        if self.trades:
            print(f"\n  {'─'*56}")
            print(f"  {'方向':<6} {'标的':<10} {'买入日':>10} {'买入价':>8} {'卖出日':>10} {'卖出价':>8} {'盈亏%':>8}")
            print(f"  {'─'*56}")
            for t in self.trades:
                if t.exit_date:
                    d = "做多" if t.direction == "long" else "做空"
                    print(f"  {d:<6} {t.symbol:<10} {t.entry_date:>10} {t.entry_price:>8.2f} "
                          f"{t.exit_date:>10} {t.exit_price:>8.2f} {t.pnl_pct:>+7.2f}%")
                else:
                    d = "做多" if t.direction == "long" else "做空"
                    print(f"  {d:<6} {t.symbol:<10} {t.entry_date:>10} {t.entry_price:>8.2f} "
                          f"{'(持仓中)':>10} {'':>8} {'':>8}")


# ------------------------------------------------------------------ #
# 技术指标辅助
# ------------------------------------------------------------------ #

def sma(closes: list[float], period: int) -> list[float | None]:
    """简单移动平均线序列。"""
    result: list[float | None] = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        result[i] = sum(closes[i - period + 1 : i + 1]) / period
    return result


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """RSI 序列。"""
    result: list[float | None] = [None] * len(closes)
    if len(closes) < period + 1:
        return result
    gains = []
    losses = []
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        result[period] = 100.0
    else:
        result[period] = 100 - 100 / (1 + avg_gain / avg_loss)

    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(diff, 0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-diff, 0)) / period
        if avg_loss == 0:
            result[i] = 100.0
        else:
            result[i] = 100 - 100 / (1 + avg_gain / avg_loss)
    return result


def ema(closes: list[float], period: int) -> list[float | None]:
    """指数移动平均线序列。"""
    result: list[float | None] = [None] * len(closes)
    if len(closes) < period:
        return result
    k = 2 / (period + 1)
    result[period - 1] = sum(closes[:period]) / period
    for i in range(period, len(closes)):
        result[i] = closes[i] * k + result[i - 1] * (1 - k)
    return result


def macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9):
    """MACD 线、信号线、柱状图。"""
    ema_fast = ema(closes, fast)
    ema_slow = ema(closes, slow)
    n = len(closes)
    macd_line: list[float | None] = [None] * n
    for i in range(n):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            macd_line[i] = ema_fast[i] - ema_slow[i]

    # 信号线 = MACD 的 EMA
    valid_macd = [v for v in macd_line if v is not None]
    sig_line: list[float | None] = [None] * n
    if len(valid_macd) >= signal:
        k = 2 / (signal + 1)
        first_idx = next(i for i in range(n) if macd_line[i] is not None)
        # 找到足够的 MACD 值算第一个 signal
        count = 0
        start_idx = first_idx
        for i in range(first_idx, n):
            if macd_line[i] is not None:
                count += 1
                if count == signal:
                    start_idx = i
                    break
        sig_line[start_idx] = sum(v for v in macd_line[first_idx:start_idx + 1] if v is not None) / signal
        for i in range(start_idx + 1, n):
            if macd_line[i] is not None and sig_line[i - 1] is not None:
                sig_line[i] = macd_line[i] * k + sig_line[i - 1] * (1 - k)

    hist: list[float | None] = [None] * n
    for i in range(n):
        if macd_line[i] is not None and sig_line[i] is not None:
            hist[i] = macd_line[i] - sig_line[i]

    return macd_line, sig_line, hist


def bollinger_bands(closes: list[float], period: int = 20, num_std: float = 2.0):
    """布林带: (upper, middle, lower)。"""
    n = len(closes)
    upper: list[float | None] = [None] * n
    middle: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n

    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        avg = sum(window) / period
        std = (sum((x - avg) ** 2 for x in window) / period) ** 0.5
        middle[i] = avg
        upper[i] = avg + num_std * std
        lower[i] = avg - num_std * std

    return upper, middle, lower


# ------------------------------------------------------------------ #
# 策略基类
# ------------------------------------------------------------------ #

class Strategy:
    """策略基类。子类实现 init() 和 next()。"""

    name: str = "BaseStrategy"
    description: str = ""
    default_params: dict = {}

    def __init__(self, params: dict | None = None):
        self.params = dict(self.default_params)
        if params:
            self.params.update(params)
        self.trades: list[Trade] = []
        self.open_trades: list[Trade] = []
        self.equity = 100.0  # 起始权益 100
        self.equity_curve: list[tuple[str, float]] = []

    def buy(self, symbol: str, date: str, price: float, size: float = 1.0):
        trade = Trade(symbol=symbol, direction="long", entry_date=date,
                      entry_price=price, size=size)
        self.open_trades.append(trade)
        self.trades.append(trade)

    def sell(self, symbol: str, date: str, price: float, size: float = 1.0):
        trade = Trade(symbol=symbol, direction="short", entry_date=date,
                      entry_price=price, size=size)
        self.open_trades.append(trade)
        self.trades.append(trade)

    def close_position(self, symbol: str, date: str, price: float):
        for trade in self.open_trades[:]:
            if trade.symbol == symbol:
                trade.close(date, price)
                self.equity += trade.pnl_pct
                self.open_trades.remove(trade)

    def has_position(self, symbol: str, direction: str | None = None) -> bool:
        for t in self.open_trades:
            if t.symbol == symbol:
                if direction is None or t.direction == direction:
                    return True
        return False

    def record_equity(self, date: str):
        self.equity_curve.append((date, self.equity))

    def run(self) -> BacktestResult:
        raise NotImplementedError

    def result(self) -> BacktestResult:
        return BacktestResult(
            strategy_name=self.name,
            params=self.params,
            trades=self.trades,
            equity_curve=self.equity_curve,
        )


# ------------------------------------------------------------------ #
# 策略 1: 油价-航空股对冲
# ------------------------------------------------------------------ #

class OilAirlineHedge(Strategy):
    """油价突破阈值时做空航空股，油价回落时平仓。

    逻辑: 油价是航空公司最大成本项（25-40%），油价飙升直接侵蚀利润。
    当 WTI > threshold 时做空航空股，跌回 exit_threshold 时平仓。
    """

    name = "油价-航空对冲"
    description = "油价突破阈值做空航空股，回落平仓"
    default_params = {
        "oil_symbol": "CL=F",
        "airline_symbols": ["0293.HK", "0753.HK", "1055.HK"],
        "threshold": 100.0,       # 油价高于此值做空航空
        "exit_threshold": 85.0,   # 油价低于此值平仓
        "stop_loss": 10.0,        # 止损百分比
    }

    def run(self) -> BacktestResult:
        oil_sym = self.params["oil_symbol"]
        airline_syms = self.params["airline_symbols"]
        threshold = self.params["threshold"]
        exit_threshold = self.params["exit_threshold"]
        stop_loss = self.params["stop_loss"]

        all_syms = [oil_sym] + airline_syms
        data = load_multi_bars(all_syms)

        if not data.get(oil_sym):
            print(f"  无原油数据 ({oil_sym})")
            return self.result()

        oil_bars = bars_to_dict(data[oil_sym])
        airline_data = {sym: bars_to_dict(data[sym]) for sym in airline_syms if data.get(sym)}
        dates = align_dates(data[oil_sym], *[data[sym] for sym in airline_data])

        if not dates:
            print("  无共同交易日数据")
            return self.result()

        for date in dates:
            oil_price = oil_bars[date].close

            for sym in airline_data:
                bar = airline_data[sym][date]

                if oil_price > threshold and not self.has_position(sym):
                    # 油价突破阈值 → 做空航空
                    self.sell(sym, date, bar.close)

                elif self.has_position(sym, "short"):
                    # 检查平仓条件
                    for trade in self.open_trades[:]:
                        if trade.symbol == sym:
                            unrealized = (trade.entry_price - bar.close) / trade.entry_price * 100
                            if oil_price < exit_threshold:
                                # 油价回落 → 平仓
                                trade.close(date, bar.close)
                                self.equity += trade.pnl_pct
                                self.open_trades.remove(trade)
                            elif unrealized < -stop_loss:
                                # 止损
                                trade.close(date, bar.close)
                                self.equity += trade.pnl_pct
                                self.open_trades.remove(trade)

            self.record_equity(date)

        # 强制平掉所有未了结持仓（用最后一天价格）
        last_date = dates[-1]
        for trade in self.open_trades[:]:
            sym = trade.symbol
            if sym in airline_data and last_date in airline_data[sym]:
                trade.close(last_date, airline_data[sym][last_date].close)
                self.equity += trade.pnl_pct
                self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 2: 油价动量
# ------------------------------------------------------------------ #

class OilMomentum(Strategy):
    """油价均线突破动量策略。

    油价收盘突破 MA_fast 且 MA_fast > MA_slow → 做多原油ETF
    油价跌破 MA_fast 或 MA_fast < MA_slow → 平仓
    """

    name = "原油动量突破"
    description = "油价均线金叉做多原油ETF，死叉平仓"
    default_params = {
        "oil_symbol": "CL=F",
        "trade_symbol": "USO",  # 用 ETF 交易
        "fast_period": 5,
        "slow_period": 20,
        "stop_loss": 8.0,
    }

    def run(self) -> BacktestResult:
        oil_sym = self.params["oil_symbol"]
        trade_sym = self.params["trade_symbol"]
        fast = self.params["fast_period"]
        slow = self.params["slow_period"]
        stop_loss = self.params["stop_loss"]

        data = load_multi_bars([oil_sym, trade_sym])
        if not data.get(oil_sym) or not data.get(trade_sym):
            print(f"  缺少数据: {oil_sym} 或 {trade_sym}")
            return self.result()

        oil_bars = data[oil_sym]
        trade_bars_dict = bars_to_dict(data[trade_sym])
        dates = align_dates(oil_bars, data[trade_sym])

        if len(dates) < slow + 1:
            print(f"  数据不足 ({len(dates)} 天，需要至少 {slow + 1} 天)")
            return self.result()

        oil_closes = [bars_to_dict(oil_bars)[d].close for d in dates]
        ma_fast = sma(oil_closes, fast)
        ma_slow = sma(oil_closes, slow)

        for i, date in enumerate(dates):
            if ma_fast[i] is None or ma_slow[i] is None:
                self.record_equity(date)
                continue

            if date not in trade_bars_dict:
                self.record_equity(date)
                continue

            price = trade_bars_dict[date].close

            if ma_fast[i] > ma_slow[i] and not self.has_position(trade_sym):
                # 金叉 → 做多
                self.buy(trade_sym, date, price)

            elif self.has_position(trade_sym, "long"):
                for trade in self.open_trades[:]:
                    if trade.symbol == trade_sym:
                        unrealized = (price - trade.entry_price) / trade.entry_price * 100
                        if ma_fast[i] < ma_slow[i]:
                            # 死叉 → 平仓
                            trade.close(date, price)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)
                        elif unrealized < -stop_loss:
                            trade.close(date, price)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)

            self.record_equity(date)

        last_date = dates[-1]
        for trade in self.open_trades[:]:
            if last_date in trade_bars_dict:
                trade.close(last_date, trade_bars_dict[last_date].close)
                self.equity += trade.pnl_pct
                self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 3: RSI 均值回归
# ------------------------------------------------------------------ #

class RSIMeanReversion(Strategy):
    """RSI 超卖买入，超买卖出。

    适合震荡行情，对区间波动的标的效果好。
    """

    name = "RSI均值回归"
    description = "RSI超卖买入，超买卖出"
    default_params = {
        "symbol": "0883.HK",
        "rsi_period": 14,
        "oversold": 30.0,
        "overbought": 70.0,
        "stop_loss": 8.0,
    }

    def run(self) -> BacktestResult:
        sym = self.params["symbol"]
        period = self.params["rsi_period"]
        oversold = self.params["oversold"]
        overbought = self.params["overbought"]
        stop_loss = self.params["stop_loss"]

        bars = load_bars(sym)
        if len(bars) < period + 2:
            print(f"  数据不足 ({len(bars)} 天)")
            return self.result()

        closes = [b.close for b in bars]
        rsi_vals = rsi(closes, period)

        for i, bar in enumerate(bars):
            if rsi_vals[i] is None:
                self.record_equity(bar.date)
                continue

            if rsi_vals[i] < oversold and not self.has_position(sym):
                self.buy(sym, bar.date, bar.close)

            elif self.has_position(sym, "long"):
                for trade in self.open_trades[:]:
                    if trade.symbol == sym:
                        unrealized = (bar.close - trade.entry_price) / trade.entry_price * 100
                        if rsi_vals[i] > overbought:
                            trade.close(bar.date, bar.close)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)
                        elif unrealized < -stop_loss:
                            trade.close(bar.date, bar.close)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)

            self.record_equity(bar.date)

        last = bars[-1]
        for trade in self.open_trades[:]:
            trade.close(last.date, last.close)
            self.equity += trade.pnl_pct
            self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 4: MACD 趋势跟踪
# ------------------------------------------------------------------ #

class MACDTrend(Strategy):
    """MACD 柱状图翻正做多，翻负平仓。

    经典趋势跟踪策略。
    """

    name = "MACD趋势跟踪"
    description = "MACD柱状图翻正做多，翻负平仓"
    default_params = {
        "symbol": "CL=F",
        "fast": 12,
        "slow": 26,
        "signal": 9,
        "stop_loss": 8.0,
    }

    def run(self) -> BacktestResult:
        sym = self.params["symbol"]
        fast_p = self.params["fast"]
        slow_p = self.params["slow"]
        signal_p = self.params["signal"]
        stop_loss = self.params["stop_loss"]

        bars = load_bars(sym)
        if len(bars) < slow_p + signal_p + 1:
            print(f"  数据不足 ({len(bars)} 天)")
            return self.result()

        closes = [b.close for b in bars]
        _, _, hist = macd(closes, fast_p, slow_p, signal_p)

        prev_hist = None
        for i, bar in enumerate(bars):
            cur_hist = hist[i]

            if cur_hist is not None and prev_hist is not None:
                # 柱状图从负翻正 → 做多
                if prev_hist <= 0 and cur_hist > 0 and not self.has_position(sym):
                    self.buy(sym, bar.date, bar.close)

                # 柱状图从正翻负 → 平仓
                elif prev_hist >= 0 and cur_hist < 0 and self.has_position(sym, "long"):
                    self.close_position(sym, bar.date, bar.close)

                # 止损
                elif self.has_position(sym, "long"):
                    for trade in self.open_trades[:]:
                        if trade.symbol == sym:
                            unrealized = (bar.close - trade.entry_price) / trade.entry_price * 100
                            if unrealized < -stop_loss:
                                trade.close(bar.date, bar.close)
                                self.equity += trade.pnl_pct
                                self.open_trades.remove(trade)

            if cur_hist is not None:
                prev_hist = cur_hist

            self.record_equity(bar.date)

        last = bars[-1]
        for trade in self.open_trades[:]:
            trade.close(last.date, last.close)
            self.equity += trade.pnl_pct
            self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 5: 布林带突破
# ------------------------------------------------------------------ #

class BollingerBreakout(Strategy):
    """布林带策略。

    价格触及下轨买入，触及上轨卖出。
    """

    name = "布林带均值回归"
    description = "触及布林带下轨买入，上轨卖出"
    default_params = {
        "symbol": "GC=F",
        "period": 20,
        "num_std": 2.0,
        "stop_loss": 5.0,
    }

    def run(self) -> BacktestResult:
        sym = self.params["symbol"]
        period = self.params["period"]
        num_std = self.params["num_std"]
        stop_loss = self.params["stop_loss"]

        bars = load_bars(sym)
        if len(bars) < period + 1:
            print(f"  数据不足 ({len(bars)} 天)")
            return self.result()

        closes = [b.close for b in bars]
        upper, middle, lower = bollinger_bands(closes, period, num_std)

        for i, bar in enumerate(bars):
            if lower[i] is None:
                self.record_equity(bar.date)
                continue

            if bar.close <= lower[i] and not self.has_position(sym):
                self.buy(sym, bar.date, bar.close)

            elif self.has_position(sym, "long"):
                for trade in self.open_trades[:]:
                    if trade.symbol == sym:
                        unrealized = (bar.close - trade.entry_price) / trade.entry_price * 100
                        if bar.close >= upper[i]:
                            trade.close(bar.date, bar.close)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)
                        elif unrealized < -stop_loss:
                            trade.close(bar.date, bar.close)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)

            self.record_equity(bar.date)

        last = bars[-1]
        for trade in self.open_trades[:]:
            trade.close(last.date, last.close)
            self.equity += trade.pnl_pct
            self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 6: 黄金避险联动
# ------------------------------------------------------------------ #

class GoldHaven(Strategy):
    """油价暴涨时买入黄金避险。

    逻辑: 油价急涨 → 滞胀预期 → 黄金避险需求上升。
    """

    name = "黄金避险联动"
    description = "油价单周涨幅超阈值时买入黄金"
    default_params = {
        "oil_symbol": "CL=F",
        "gold_symbol": "GC=F",
        "weekly_surge": 8.0,     # 油价5日涨幅超8%触发
        "hold_days": 10,         # 持有10个交易日
        "stop_loss": 3.0,
    }

    def run(self) -> BacktestResult:
        oil_sym = self.params["oil_symbol"]
        gold_sym = self.params["gold_symbol"]
        surge = self.params["weekly_surge"]
        hold = self.params["hold_days"]
        stop_loss = self.params["stop_loss"]

        data = load_multi_bars([oil_sym, gold_sym])
        if not data.get(oil_sym) or not data.get(gold_sym):
            print(f"  缺少数据")
            return self.result()

        oil_d = bars_to_dict(data[oil_sym])
        gold_d = bars_to_dict(data[gold_sym])
        dates = align_dates(data[oil_sym], data[gold_sym])

        hold_until: str | None = None

        for i, date in enumerate(dates):
            gold_price = gold_d[date].close

            # 计算5日涨幅
            if i >= 5:
                oil_5d_ago = oil_d[dates[i - 5]].close
                oil_now = oil_d[date].close
                oil_chg = (oil_now - oil_5d_ago) / oil_5d_ago * 100

                if oil_chg > surge and not self.has_position(gold_sym):
                    self.buy(gold_sym, date, gold_price)
                    if i + hold < len(dates):
                        hold_until = dates[i + hold]
                    else:
                        hold_until = dates[-1]

            if self.has_position(gold_sym, "long"):
                for trade in self.open_trades[:]:
                    if trade.symbol == gold_sym:
                        unrealized = (gold_price - trade.entry_price) / trade.entry_price * 100
                        if hold_until and date >= hold_until:
                            trade.close(date, gold_price)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)
                            hold_until = None
                        elif unrealized < -stop_loss:
                            trade.close(date, gold_price)
                            self.equity += trade.pnl_pct
                            self.open_trades.remove(trade)
                            hold_until = None

            self.record_equity(date)

        last_date = dates[-1]
        for trade in self.open_trades[:]:
            trade.close(last_date, gold_d[last_date].close)
            self.equity += trade.pnl_pct
            self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 7: WTI-布伦特价差套利
# ------------------------------------------------------------------ #

class OilSpreadArb(Strategy):
    """WTI-布伦特价差均值回归套利。

    正常情况下布伦特比WTI贵$3-8。当价差偏离均值过大时交易回归：
    - 价差异常扩大（布伦特远贵于WTI）→ 做多WTI、做空布伦特
    - 价差异常缩小或反转（WTI反超布伦特）→ 做空WTI、做多布伦特
    用单边简化：价差反转时做空WTI（因为WTI被投机过度推高）。
    """

    name = "WTI-布伦特价差"
    description = "WTI反超布伦特时做空WTI，价差回归时平仓"
    default_params = {
        "wti_symbol": "CL=F",
        "brent_symbol": "BZ=F",
        "spread_ma_period": 10,      # 价差均线周期
        "entry_std": 1.5,            # 偏离几个标准差入场
        "stop_loss": 8.0,
    }

    def run(self) -> BacktestResult:
        wti_sym = self.params["wti_symbol"]
        brt_sym = self.params["brent_symbol"]
        ma_period = int(self.params["spread_ma_period"])
        entry_std = self.params["entry_std"]
        stop_loss = self.params["stop_loss"]

        data = load_multi_bars([wti_sym, brt_sym])
        if not data.get(wti_sym) or not data.get(brt_sym):
            print(f"  缺少数据: {wti_sym} 或 {brt_sym}")
            return self.result()

        wti_d = bars_to_dict(data[wti_sym])
        brt_d = bars_to_dict(data[brt_sym])
        dates = align_dates(data[wti_sym], data[brt_sym])

        if len(dates) < ma_period + 1:
            print(f"  数据不足 ({len(dates)} 天)")
            return self.result()

        # 计算每日价差序列 (Brent - WTI)
        spreads = [brt_d[d].close - wti_d[d].close for d in dates]

        # 计算价差的移动均线和标准差
        spread_ma: list[float | None] = [None] * len(dates)
        spread_std_vals: list[float | None] = [None] * len(dates)
        for i in range(ma_period - 1, len(dates)):
            window = spreads[i - ma_period + 1 : i + 1]
            avg = sum(window) / ma_period
            std = (sum((x - avg) ** 2 for x in window) / ma_period) ** 0.5
            spread_ma[i] = avg
            spread_std_vals[i] = std

        for i, date in enumerate(dates):
            if spread_ma[i] is None:
                self.record_equity(date)
                continue

            wti_price = wti_d[date].close
            current_spread = spreads[i]
            mean = spread_ma[i]
            std = spread_std_vals[i]

            if std == 0:
                self.record_equity(date)
                continue

            z_score = (current_spread - mean) / std

            # 价差异常缩小（WTI反超布伦特）→ 做空WTI
            if z_score < -entry_std and not self.has_position(wti_sym):
                self.sell(wti_sym, date, wti_price)

            # 价差异常扩大（布伦特远贵于WTI）→ 做多WTI
            elif z_score > entry_std and not self.has_position(wti_sym, "long"):
                if self.has_position(wti_sym, "short"):
                    self.close_position(wti_sym, date, wti_price)
                self.buy(wti_sym, date, wti_price)

            # 平仓条件：价差回归均值
            elif self.has_position(wti_sym):
                for trade in self.open_trades[:]:
                    if trade.symbol != wti_sym:
                        continue
                    unrealized = (
                        (wti_price - trade.entry_price) / trade.entry_price * 100
                        if trade.direction == "long"
                        else (trade.entry_price - wti_price) / trade.entry_price * 100
                    )
                    # 价差回到均值附近 → 平仓
                    if abs(z_score) < 0.5:
                        trade.close(date, wti_price)
                        self.equity += trade.pnl_pct
                        self.open_trades.remove(trade)
                    elif unrealized < -stop_loss:
                        trade.close(date, wti_price)
                        self.equity += trade.pnl_pct
                        self.open_trades.remove(trade)

            self.record_equity(date)

        # 强制平仓
        last_date = dates[-1]
        for trade in self.open_trades[:]:
            price = wti_d[last_date].close
            trade.close(last_date, price)
            self.equity += trade.pnl_pct
            self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略 8: 油价见顶信号（RSI背离 + 价差反转）
# ------------------------------------------------------------------ #

class OilTopSignal(Strategy):
    """综合油价见顶信号策略。

    当同时满足以下条件时做空原油ETF：
    1. WTI RSI > 65（接近超买）
    2. WTI 反超布伦特（价差反转）
    做空后在 RSI 回到 50 以下或止损时平仓。
    """

    name = "油价见顶信号"
    description = "RSI超买+价差反转时做空原油ETF"
    default_params = {
        "wti_symbol": "CL=F",
        "brent_symbol": "BZ=F",
        "trade_symbol": "USO",
        "rsi_entry": 65.0,
        "rsi_exit": 50.0,
        "stop_loss": 10.0,
    }

    def run(self) -> BacktestResult:
        wti_sym = self.params["wti_symbol"]
        brt_sym = self.params["brent_symbol"]
        trade_sym = self.params["trade_symbol"]
        rsi_entry = self.params["rsi_entry"]
        rsi_exit = self.params["rsi_exit"]
        stop_loss = self.params["stop_loss"]

        data = load_multi_bars([wti_sym, brt_sym, trade_sym])
        for s in [wti_sym, brt_sym, trade_sym]:
            if not data.get(s):
                print(f"  缺少数据: {s}")
                return self.result()

        wti_d = bars_to_dict(data[wti_sym])
        brt_d = bars_to_dict(data[brt_sym])
        trade_d = bars_to_dict(data[trade_sym])
        dates = align_dates(data[wti_sym], data[brt_sym], data[trade_sym])

        if len(dates) < 16:
            print(f"  数据不足 ({len(dates)} 天)")
            return self.result()

        wti_closes = [wti_d[d].close for d in dates]
        rsi_vals = rsi(wti_closes)

        for i, date in enumerate(dates):
            if rsi_vals[i] is None:
                self.record_equity(date)
                continue

            spread = brt_d[date].close - wti_d[date].close
            trade_price = trade_d[date].close
            wti_rsi = rsi_vals[i]

            # 入场：RSI > 65 且 WTI 反超布伦特（价差 < 0）
            if wti_rsi > rsi_entry and spread < 0 and not self.has_position(trade_sym):
                self.sell(trade_sym, date, trade_price)

            # 平仓
            elif self.has_position(trade_sym, "short"):
                for trade in self.open_trades[:]:
                    if trade.symbol != trade_sym:
                        continue
                    unrealized = (trade.entry_price - trade_price) / trade.entry_price * 100
                    if wti_rsi < rsi_exit:
                        trade.close(date, trade_price)
                        self.equity += trade.pnl_pct
                        self.open_trades.remove(trade)
                    elif unrealized < -stop_loss:
                        trade.close(date, trade_price)
                        self.equity += trade.pnl_pct
                        self.open_trades.remove(trade)

            self.record_equity(date)

        last_date = dates[-1]
        for trade in self.open_trades[:]:
            if last_date in trade_d:
                trade.close(last_date, trade_d[last_date].close)
                self.equity += trade.pnl_pct
                self.open_trades.remove(trade)

        return self.result()


# ------------------------------------------------------------------ #
# 策略注册表
# ------------------------------------------------------------------ #

STRATEGIES: dict[str, type[Strategy]] = {
    "oil_airline": OilAirlineHedge,
    "oil_momentum": OilMomentum,
    "rsi_reversion": RSIMeanReversion,
    "macd_trend": MACDTrend,
    "bollinger": BollingerBreakout,
    "gold_haven": GoldHaven,
    "oil_spread": OilSpreadArb,
    "oil_top": OilTopSignal,
}


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

def cmd_list():
    print(f"\n可用策略 ({len(STRATEGIES)} 个):\n")
    print(f"  {'ID':<18} {'名称':<16} {'说明'}")
    print(f"  {'─'*18} {'─'*16} {'─'*30}")
    for key, cls in STRATEGIES.items():
        s = cls()
        print(f"  {key:<18} {s.name:<16} {s.description}")
    print(f"\n运行: python3 backtest.py run <策略ID>")
    print(f"全部: python3 backtest.py run all")


def cmd_run(strategy_id: str, params: dict | None = None):
    if strategy_id == "all":
        for sid in STRATEGIES:
            cmd_run(sid, params)
        return

    if strategy_id not in STRATEGIES:
        print(f"未知策略: {strategy_id}")
        print(f"可用: {', '.join(STRATEGIES.keys())}")
        return

    cls = STRATEGIES[strategy_id]
    strategy = cls(params)
    print(f"\n回测: {strategy.name} ...")
    result = strategy.run()
    result.print_report()


def main():
    args = sys.argv[1:]

    if not args or args[0] == "list":
        cmd_list()
        return

    if args[0] == "run":
        if len(args) < 2:
            print("用法: python3 backtest.py run <策略ID|all> [--param key=value ...]")
            return

        strategy_id = args[1]
        params = {}
        i = 2
        while i < len(args):
            if args[i] == "--param" and i + 1 < len(args):
                kv = args[i + 1]
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        params[k] = float(v)
                    except ValueError:
                        # 尝试列表解析
                        if "," in v:
                            params[k] = v.split(",")
                        else:
                            params[k] = v
                i += 2
            else:
                i += 1

        cmd_run(strategy_id, params if params else None)
        return

    print("用法:")
    print("  python3 backtest.py list              列出策略")
    print("  python3 backtest.py run <策略>         运行策略")
    print("  python3 backtest.py run all            运行全部")


if __name__ == "__main__":
    main()
