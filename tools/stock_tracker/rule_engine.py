#!/usr/bin/env python3
"""决策规则引擎 — 把规则变成纯函数,从 daily.csv 自动构建 context。

Phase 2 核心: 实时决策前自动过 5 规则, 不用手动填 context。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Optional

DATA_DIR = Path(__file__).parent / "data"
CSV_PATH = DATA_DIR / "daily.csv"


# ------------------------------------------------------------------ #
# Context 数据结构
# ------------------------------------------------------------------ #

@dataclass
class DecisionContext:
    """决策点上下文 (自动从 CSV 构建 + 用户补充)"""
    date: str
    symbol: str
    action: Literal["BUY", "SELL", "ADD", "REDUCE"]
    quantity: int
    price: float
    # 自动计算字段
    day_since_breakout: int = 0
    sector_trend_5d_pct: float = 0.0
    relative_strength_rank: float = 0.5
    rsi_14: float = 50.0
    ma5: float = 0.0
    ma20: float = 0.0
    ma20_deviation_pct: float = 0.0
    volume_vs_avg: float = 1.0
    # 用户补充字段 (可选)
    has_catalyst_t7: bool = False
    catalyst_desc: str = ""
    post_missed_entry: bool = False
    pyramiding_on_loser: bool = False
    position_size_pct: float = 0.3
    # 注释
    rationale: str = ""


# ------------------------------------------------------------------ #
# CSV 数据加载与指标计算
# ------------------------------------------------------------------ #

def load_bars(symbol: str, lookback: int = 30) -> list[dict]:
    """从 daily.csv 加载最近 N 日的 K 线数据"""
    if not CSV_PATH.exists():
        return []
    bars = []
    seen_dates = set()
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["symbol"] != symbol:
                continue
            try:
                bar = {
                    "date": row["date"],
                    "open": float(row["open"]) if row["open"] else 0,
                    "high": float(row["high"]) if row["high"] else 0,
                    "low": float(row["low"]) if row["low"] else 0,
                    "close": float(row["close"]) if row["close"] else 0,
                    "volume": int(float(row["volume"])) if row["volume"] else 0,
                    "change_pct": float(row["change_pct"]) if row["change_pct"] else 0,
                }
                if bar["date"] not in seen_dates:
                    bars.append(bar)
                    seen_dates.add(bar["date"])
            except (ValueError, KeyError):
                continue
    bars.sort(key=lambda b: b["date"])
    return bars[-lookback:]


def calc_ma(bars: list[dict], period: int) -> float:
    """简单移动平均"""
    if len(bars) < period:
        return 0.0
    return sum(b["close"] for b in bars[-period:]) / period


def calc_rsi(bars: list[dict], period: int = 14) -> float:
    """RSI 指标"""
    if len(bars) < period + 1:
        return 50.0
    gains, losses = 0, 0
    for i in range(1, period + 1):
        chg = bars[-i]["close"] - bars[-i - 1]["close"]
        if chg > 0:
            gains += chg
        else:
            losses -= chg
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100 - (100 / (1 + rs))


def find_breakout_day(bars: list[dict], lookback: int = 20) -> int:
    """识别最近一次突破日,返回距今天数 (0=today breakout, 1=yesterday, ...)"""
    if len(bars) < 2:
        return 999
    # 简化: 最近 N 日最高收盘距今天数
    recent = bars[-lookback:] if len(bars) >= lookback else bars
    max_idx = max(range(len(recent)), key=lambda i: recent[i]["close"])
    return len(recent) - 1 - max_idx


def volume_vs_avg(bars: list[dict], period: int = 20) -> float:
    """最新日成交量 vs 近 N 日均量"""
    if len(bars) < period + 1:
        return 1.0
    latest = bars[-1]["volume"]
    avg = sum(b["volume"] for b in bars[-period - 1:-1]) / period
    return latest / avg if avg > 0 else 1.0


def calc_sector_trend(sector_symbols: list[str], days: int = 5) -> float:
    """板块近 N 日平均涨跌幅"""
    trends = []
    for sym in sector_symbols:
        bars = load_bars(sym, days + 2)
        if len(bars) < 2:
            continue
        chg = (bars[-1]["close"] - bars[-days - 1]["close"]) / bars[-days - 1]["close"] if len(bars) >= days + 1 else 0
        trends.append(chg)
    return sum(trends) / len(trends) if trends else 0.0


def calc_relative_strength(symbol: str, sector_symbols: list[str], days: int = 5) -> float:
    """相对强势排名 0-1 (1=最强)"""
    perfs = []
    for sym in [symbol] + sector_symbols:
        bars = load_bars(sym, days + 2)
        if len(bars) < days + 1:
            perfs.append((sym, 0))
            continue
        perf = (bars[-1]["close"] - bars[-days - 1]["close"]) / bars[-days - 1]["close"]
        perfs.append((sym, perf))
    perfs.sort(key=lambda x: x[1], reverse=True)
    for i, (sym, _) in enumerate(perfs):
        if sym == symbol:
            return 1 - (i / (len(perfs) - 1)) if len(perfs) > 1 else 0.5
    return 0.5


# ------------------------------------------------------------------ #
# 板块映射 (扩展 config)
# ------------------------------------------------------------------ #

SECTOR_MAP = {
    # AI LLM 应用层
    "2513.HK": ["0100.HK", "9988.HK", "0700.HK"],  # 智谱 vs MiniMax/阿里/腾讯
    "0100.HK": ["2513.HK", "9988.HK", "0700.HK"],
    # 港股互联网
    "3690.HK": ["0700.HK", "9988.HK", "9618.HK"],
    "9988.HK": ["0700.HK", "3690.HK", "9618.HK"],
    # 半导体
    "0981.HK": ["1347.HK", "7709.HK", "0981.HK"],
    "1347.HK": ["0981.HK", "7709.HK"],
    # 消费
    "9992.HK": ["0700.HK", "3690.HK"],
    # 美股 AI
    "NVDA": ["AMD", "AVGO", "TSM"],
    "AMD": ["NVDA", "AVGO"],
    "SNDK": ["MU", "MRVL"],
}


def get_sector_peers(symbol: str) -> list[str]:
    return SECTOR_MAP.get(symbol, [])


# ------------------------------------------------------------------ #
# 自动构建 Context
# ------------------------------------------------------------------ #

def build_context(
    symbol: str,
    action: str,
    price: float,
    quantity: int = 0,
    date: str | None = None,
    # 用户可选补充
    has_catalyst_t7: bool = False,
    catalyst_desc: str = "",
    post_missed_entry: bool = False,
    position_size_pct: float = 0.3,
    rationale: str = "",
) -> DecisionContext:
    """从 daily.csv 自动构建决策 context, 用户只需提供基本参数"""
    date = date or datetime.now().strftime("%Y-%m-%d %H:%M")
    bars = load_bars(symbol, 30)

    ctx = DecisionContext(
        date=date,
        symbol=symbol,
        action=action,
        quantity=quantity,
        price=price,
        has_catalyst_t7=has_catalyst_t7,
        catalyst_desc=catalyst_desc,
        post_missed_entry=post_missed_entry,
        position_size_pct=position_size_pct,
        rationale=rationale,
    )

    if len(bars) >= 5:
        ctx.ma5 = calc_ma(bars, 5)
    if len(bars) >= 20:
        ctx.ma20 = calc_ma(bars, 20)
        ctx.ma20_deviation_pct = (price - ctx.ma20) / ctx.ma20 if ctx.ma20 else 0
    if len(bars) >= 15:
        ctx.rsi_14 = calc_rsi(bars, 14)
    if len(bars) >= 2:
        ctx.day_since_breakout = find_breakout_day(bars, 20)
    if len(bars) >= 21:
        ctx.volume_vs_avg = volume_vs_avg(bars, 20)

    # 板块数据
    peers = get_sector_peers(symbol)
    if peers:
        ctx.sector_trend_5d_pct = calc_sector_trend(peers, 5)
        ctx.relative_strength_rank = calc_relative_strength(symbol, peers, 5)

    # 检测 pyramiding (需要读决策日志,暂不自动判断)
    # 这个需要从 portfolio.json 或 decision_log.json 读当前持仓
    # TODO: 集成 portfolio.json 读取

    return ctx


# ------------------------------------------------------------------ #
# 规则函数 (纯函数,可独立测试)
# ------------------------------------------------------------------ #

def rule_gatekeeper_5(ctx: DecisionContext) -> dict:
    """Buy Gatekeeper 5 规则"""
    if ctx.action not in ("BUY", "ADD"):
        return {"applicable": False, "reason": "not a buy action"}

    rules = {
        "catalyst_t7": ctx.has_catalyst_t7,
        "sector_direction": ctx.sector_trend_5d_pct > 0.02,
        "relative_strength": ctx.relative_strength_rank >= 0.7,
        "emotion_calm": not ctx.post_missed_entry,
        "position_discipline": (
            not ctx.pyramiding_on_loser
            and ctx.day_since_breakout <= 2
            and ctx.position_size_pct <= 0.5
        ),
    }
    score = sum(rules.values())
    verdict = "BUY" if score >= 3 else "REJECT"

    return {
        "applicable": True,
        "rules": rules,
        "score": score,
        "verdict": verdict,
        "failed": [k for k, v in rules.items() if not v],
    }


def rule_rr_threshold(price: float, target: float, stop: float) -> dict:
    """R:R 铁律 (>= 2:1)"""
    if stop >= price:
        return {"applicable": False, "reason": "stop must be below entry"}
    upside = target - price
    downside = price - stop
    rr = upside / downside if downside > 0 else float("inf")
    return {
        "applicable": True,
        "upside": upside,
        "downside": downside,
        "rr": rr,
        "verdict": "PASS" if rr >= 2 else "FAIL",
    }


def rule_position_classification(symbol: str, holdings_classification: dict) -> dict:
    """Position Classification (分类先行)"""
    if symbol not in holdings_classification:
        return {
            "applicable": False,
            "reason": f"{symbol} not in classified holdings",
            "suggestion": "ask user to classify first",
        }
    return {
        "applicable": True,
        "classification": holdings_classification[symbol],
        "rules_to_apply": {
            "短线": ["技术分析", "派发信号", "R:R"],
            "长线": ["基本面变化", "moat 监控"],
            "对冲": ["对冲有效性"],
            "打新": ["IPO 策略"],
        }.get(holdings_classification[symbol], []),
    }


def rule_fee_impact(gross_amount: float, min_fee: float = 100, rate: float = 0.0025) -> dict:
    """手续费影响评估 (港股 max(0.25%, $100))"""
    fee = max(gross_amount * rate, min_fee)
    pct = fee / gross_amount * 100
    warning = "⚠️ 昂贵" if pct > 0.8 else "✅ 合理"
    return {
        "fee": fee,
        "pct": pct,
        "warning": warning,
    }


# ------------------------------------------------------------------ #
# 综合决策报告
# ------------------------------------------------------------------ #

def full_decision_check(
    ctx: DecisionContext,
    target: float | None = None,
    stop: float | None = None,
    holdings_classification: dict | None = None,
) -> dict:
    """综合所有规则, 给出最终决策报告"""
    report = {
        "date": ctx.date,
        "symbol": ctx.symbol,
        "action": ctx.action,
        "price": ctx.price,
        "context": {
            "ma5": round(ctx.ma5, 2),
            "ma20": round(ctx.ma20, 2),
            "ma20_dev_pct": round(ctx.ma20_deviation_pct * 100, 2),
            "rsi_14": round(ctx.rsi_14, 1),
            "day_since_breakout": ctx.day_since_breakout,
            "sector_trend_5d": round(ctx.sector_trend_5d_pct * 100, 2),
            "relative_strength": round(ctx.relative_strength_rank, 2),
            "volume_vs_avg": round(ctx.volume_vs_avg, 2),
        },
        "rules": {},
        "verdict": "PENDING",
    }

    # Gatekeeper 5
    gk = rule_gatekeeper_5(ctx)
    report["rules"]["gatekeeper_5"] = gk

    # R:R
    if target and stop:
        rr = rule_rr_threshold(ctx.price, target, stop)
        report["rules"]["rr_threshold"] = rr

    # Classification
    if holdings_classification:
        pc = rule_position_classification(ctx.symbol, holdings_classification)
        report["rules"]["position_classification"] = pc

    # Fee
    gross = ctx.price * ctx.quantity if ctx.quantity else 0
    if gross > 0:
        fee = rule_fee_impact(gross)
        report["rules"]["fee_impact"] = fee

    # 综合判定
    verdict_parts = []
    if gk.get("applicable"):
        verdict_parts.append(gk["verdict"])
    if report["rules"].get("rr_threshold", {}).get("applicable"):
        verdict_parts.append(report["rules"]["rr_threshold"]["verdict"])

    if "REJECT" in verdict_parts or "FAIL" in verdict_parts:
        report["verdict"] = "REJECT"
    elif "BUY" in verdict_parts and "PASS" in verdict_parts:
        report["verdict"] = "APPROVED"
    elif "BUY" in verdict_parts:
        report["verdict"] = "APPROVED (no R:R checked)"
    else:
        report["verdict"] = "INCOMPLETE"

    return report


if __name__ == "__main__":
    # 自测
    ctx = build_context(
        symbol="2513.HK",
        action="BUY",
        price=870,
        quantity=100,
        has_catalyst_t7=False,
        post_missed_entry=False,
        position_size_pct=0.3,
    )
    report = full_decision_check(ctx, target=985, stop=825)
    import json
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
