#!/usr/bin/env python3
"""决策规则回测引擎 — 用历史交易点验证 4 层决策规则的有效性。

与 backtest.py (量化策略回测) 不同,本模块回测的是【决策规则】本身:
- Gatekeeper 5 规则
- Capital Reallocation 规则
- Plan-to-Execute 规则
- Position Classification 规则

输入: 历史决策点 (date, symbol, action, context)
输出: 规则会拦截哪些决策 / 节省多少机会成本 / 规则健康度
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class DecisionContext:
    """决策点的市场上下文快照"""
    date: str
    symbol: str
    action: Literal["BUY", "SELL", "ADD", "REDUCE"]
    quantity: int
    price: float
    # 市场状态
    day_since_breakout: int = 0  # 0=breakout day, 1=day2, ...
    sector_trend_5d_pct: float = 0.0
    relative_strength_rank: float = 0.5  # 0.0-1.0, 1.0=最强
    has_catalyst_t7: bool = False
    catalyst_desc: str = ""
    rsi_14: float = 50.0
    ma20_deviation_pct: float = 0.0
    # 情绪上下文
    post_missed_entry: bool = False
    pyramiding_on_loser: bool = False  # 加仓浮亏头寸
    position_size_pct: float = 0.3  # 占现金比例
    # 结果
    actual_pnl: float = 0.0
    optimal_pnl: float = 0.0
    rationale: str = ""


def gatekeeper_5_rules(ctx: DecisionContext) -> dict:
    """Gatekeeper 5 规则 — 买入前必过过滤器"""
    if ctx.action not in ("BUY", "ADD"):
        return {"applicable": False}

    # 规则 1: T+7 硬催化
    rule1_catalyst = ctx.has_catalyst_t7

    # 规则 2: 板块方向向上 (5日跑赢大盘 >2%)
    rule2_sector = ctx.sector_trend_5d_pct > 0.02

    # 规则 3: 相对强势排名前 30%
    rule3_rs = ctx.relative_strength_rank >= 0.7

    # 规则 4: 情绪冷静
    rule4_emotion = not ctx.post_missed_entry

    # 规则 5: 仓位纪律 (非浮亏加仓 + 非 Day3+追高 + 非满仓先锋)
    rule5_discipline = (
        not ctx.pyramiding_on_loser
        and ctx.day_since_breakout <= 2
        and ctx.position_size_pct <= 0.5
    )

    passed = [rule1_catalyst, rule2_sector, rule3_rs, rule4_emotion, rule5_discipline]
    score = sum(passed)
    verdict = "BUY" if score >= 3 else "REJECT"

    return {
        "applicable": True,
        "rule1_catalyst": rule1_catalyst,
        "rule2_sector": rule2_sector,
        "rule3_rs": rule3_rs,
        "rule4_emotion": rule4_emotion,
        "rule5_discipline": rule5_discipline,
        "score": score,
        "verdict": verdict,
        "failed_rules": [
            name for name, p in zip(
                ["catalyst", "sector", "relative_strength", "emotion", "discipline"],
                passed,
            ) if not p
        ],
    }


def capital_reallocation_rule(ctx: DecisionContext, weakest_in_portfolio: dict | None = None) -> dict:
    """资本重配规则 — 最弱仓位是否应让位给更好机会"""
    if ctx.action != "ADD" or not ctx.pyramiding_on_loser:
        return {"applicable": False}

    # 如果是浮亏加仓,触发警报:应该用这笔钱去抓更好的机会
    return {
        "applicable": True,
        "verdict": "REJECT_ADD_CONSIDER_SWAP",
        "reason": (
            f"当前{ctx.symbol}浮亏,加仓 = Averaging Down (违反 Livermore)。"
            f"若同时存在 R:R > 2:1 的其他机会,应考虑止损释放资金。"
        ),
    }


def plan_execute_gap_check(pending_triggers: list[dict], current_prices: dict) -> list[dict]:
    """Plan-to-Execute Gap — 扫描 pending 再入场计划是否触发"""
    alerts = []
    for trigger in pending_triggers:
        symbol = trigger["symbol"]
        if symbol not in current_prices:
            continue
        current = current_prices[symbol]
        target = trigger["trigger_price"]
        # 下行触发 (等回调)
        if current <= target:
            alerts.append({
                "symbol": symbol,
                "trigger_price": target,
                "current_price": current,
                "action": trigger.get("action", "limit_buy"),
                "quantity": trigger.get("position_size", 0),
                "message": f"🚨 {symbol} 触及 {target} (现价 {current}),执行计划",
            })
    return alerts


# ------------------------------------------------------------------ #
# 历史决策数据集 (2026-04-09 至 2026-04-16)
# ------------------------------------------------------------------ #

HISTORICAL_DECISIONS = [
    DecisionContext(
        date="2026-04-10 09:35",
        symbol="2513.HK",
        action="BUY",
        quantity=100,
        price=950.0,
        # Zhipu 4/9 breakout +12.8% to $979, 4/10 open $955
        day_since_breakout=1,
        sector_trend_5d_pct=0.08,  # AI 板块强势
        relative_strength_rank=0.95,  # 智谱领涨
        has_catalyst_t7=False,  # 无明确催化,纯动量
        rsi_14=78.0,  # 超买
        ma20_deviation_pct=0.15,  # 远高于 MA20
        post_missed_entry=True,  # 4/9 错过入场
        pyramiding_on_loser=False,
        position_size_pct=0.85,  # 满仓先锋 (100股@950=95K占大部分现金)
        actual_pnl=-2000,
        optimal_pnl=6950,  # 等回调到 920 买 30 股 +1950, 890 买 50股 +5000
        rationale="4/9错过 missed entry,4/10 Day2 FOMO 追高",
    ),
    DecisionContext(
        date="2026-04-10 10:00",
        symbol="0100.HK",
        action="BUY",
        quantity=20,
        price=948.0,
        # MiniMax 4/8 已经在 weakening, 4/10 买入
        day_since_breakout=5,  # MiniMax breakout 早就过了
        sector_trend_5d_pct=0.08,
        relative_strength_rank=0.4,  # 比智谱弱,板块内 #2-3
        has_catalyst_t7=False,
        rsi_14=55.0,
        ma20_deviation_pct=-0.02,  # 略低于 MA20, weakening
        post_missed_entry=True,  # 智谱错过补位 MiniMax
        pyramiding_on_loser=False,
        position_size_pct=0.17,  # 20股@948=19K, 占现金比例合理
        actual_pnl=-480,  # 40股中20股的浮亏 (-2.57% × 18960)
        optimal_pnl=0,  # 不买 = 无损失
        rationale="智谱错过后的补位交易,违反能力圈+相对强弱",
    ),
    DecisionContext(
        date="2026-04-15 10:14",
        symbol="0100.HK",
        action="ADD",
        quantity=20,
        price=923.0,
        # MiniMax 当日 panic -11.62%,加仓试图摊平
        day_since_breakout=10,
        sector_trend_5d_pct=-0.05,  # 板块分化,MiniMax 下跌
        relative_strength_rank=0.3,  # 最弱
        has_catalyst_t7=False,
        rsi_14=30.0,  # 超卖
        ma20_deviation_pct=-0.12,
        post_missed_entry=False,
        pyramiding_on_loser=True,  # ⚠️ 关键: 加仓浮亏头寸
        position_size_pct=0.17,
        actual_pnl=-480,  # 另 20股浮亏
        optimal_pnl=5000,  # 该资金若买智谱 @885 = +5K
        rationale="Averaging Down 伪装成 Pyramiding,资金本应流向智谱 panic entry",
    ),
    DecisionContext(
        date="2026-04-16 14:25",
        symbol="3690.HK",
        action="BUY",
        quantity=100,
        price=88.70,
        # 美团 4/16 买入,跨能力圈
        day_since_breakout=2,  # 4/15/4/16 连涨第2天
        sector_trend_5d_pct=-0.02,  # 消费互联网弱于AI
        relative_strength_rank=0.2,  # 消费股最弱
        has_catalyst_t7=False,  # 财报在5/15之后
        rsi_14=58.0,
        ma20_deviation_pct=0.05,
        post_missed_entry=False,
        pyramiding_on_loser=False,
        position_size_pct=0.08,  # 8.87K 占现金
        actual_pnl=-325,
        optimal_pnl=0,  # 不买
        rationale="替代品陷阱,off-thesis (非AI能力圈),0/5 规则失败",
    ),
]


def run_backtest():
    """运行完整规则回测并输出报告"""
    print("=" * 80)
    print("决策规则回测 — Phase 1 Demo (2026-04-09 至 2026-04-16)")
    print("=" * 80)
    print()

    total_actual = 0
    total_optimal = 0
    rejected_count = 0

    print(f"{'日期':<18} {'标的':<12} {'动作':<6} {'价格':<8} {'5规则得分':<10} {'判定':<8} {'实际PnL':<10} {'最优PnL':<10}")
    print("-" * 100)

    for ctx in HISTORICAL_DECISIONS:
        result = gatekeeper_5_rules(ctx)
        verdict = result.get("verdict", "N/A")
        score_str = f"{result.get('score', 0)}/5"
        if verdict == "REJECT":
            rejected_count += 1
        total_actual += ctx.actual_pnl
        total_optimal += ctx.optimal_pnl

        print(f"{ctx.date:<18} {ctx.symbol:<12} {ctx.action:<6} "
              f"{ctx.price:<8.2f} {score_str:<10} {verdict:<8} "
              f"{ctx.actual_pnl:<10.0f} {ctx.optimal_pnl:<10.0f}")

    print("-" * 100)
    print(f"{'合计':<44} {' ':<18} "
          f"{total_actual:<10.0f} {total_optimal:<10.0f}")
    print()

    swing = total_optimal - total_actual
    print(f"📊 回测结论")
    print(f"  规则拦截率: {rejected_count}/{len(HISTORICAL_DECISIONS)} = {rejected_count/len(HISTORICAL_DECISIONS)*100:.0f}%")
    print(f"  实际 PnL:   {total_actual:+.0f} HKD")
    print(f"  最优 PnL:   {total_optimal:+.0f} HKD")
    print(f"  规则价值:   {swing:+.0f} HKD (若当时启用规则)")
    print()

    print("📋 逐条决策诊断")
    print("-" * 80)
    for ctx in HISTORICAL_DECISIONS:
        result = gatekeeper_5_rules(ctx)
        if not result.get("applicable"):
            continue
        print(f"\n{ctx.date} {ctx.symbol} @{ctx.price}")
        print(f"  理由: {ctx.rationale}")
        print(f"  5 规则: 催化={result['rule1_catalyst']} | "
              f"板块={result['rule2_sector']} | "
              f"强势={result['rule3_rs']} | "
              f"冷静={result['rule4_emotion']} | "
              f"纪律={result['rule5_discipline']}")
        if result['failed_rules']:
            print(f"  失败规则: {', '.join(result['failed_rules'])}")
        print(f"  结果: 实际 {ctx.actual_pnl:+.0f} HKD vs 最优 {ctx.optimal_pnl:+.0f} HKD → 差距 {ctx.optimal_pnl - ctx.actual_pnl:+.0f}")

        # 资本重配检查 (仅对 ADD)
        cap_result = capital_reallocation_rule(ctx)
        if cap_result.get("applicable"):
            print(f"  🔴 Capital Reallocation: {cap_result['verdict']}")
            print(f"     {cap_result['reason']}")

    print()
    print("=" * 80)
    print("✅ Phase 1 完成。规则系统基线建立。")
    print("=" * 80)


# ------------------------------------------------------------------ #
# Pending Plans (价格触发器)
# ------------------------------------------------------------------ #

PENDING_PLANS = [
    # 智谱再入场 (修正: 1手=100股,R:R≥2铁律,使用真实panic low 825)
    {
        "symbol": "2513.HK",
        "trigger_price": 870,
        "action": "limit_buy 100股",
        "direction": "down",
        "level": "zhipu_reentry",
        "rationale": "R:R 2.55 (target 985, stop 825=4/15真实panic low)",
        "notes": "4/21 盘中已到 895,距 870 仅 2.9%,本周触发概率 40-50%",
        "expire": "2026-05-20",
    },
    # MiniMax contrarian hold (合并 target_1+2 一次卖 40股 省$100手续费)
    {
        "symbol": "0100.HK",
        "trigger_price": 970,
        "action": "take_profit 40股 (全清)",
        "direction": "up",
        "level": "minimax_target_full_exit",
        "notes": "合并 20+20 为一次 40 股卖出,节省 $100 手续费",
    },
    {
        "symbol": "0100.HK",
        "trigger_price": 847.5,
        "action": "stop_loss 40股 (全清)",
        "direction": "down",
        "level": "minimax_panic_low",
    },
    # 美团 (方案 D: 跟踪止损 + 硬时间止损 + 硬价位止损)
    {
        "symbol": "3690.HK",
        "trigger_price": 83.80,
        "action": "stop_loss 100股 (全清)",
        "direction": "down",
        "level": "meituan_trailing_stop",
        "notes": "初始止损 83.80, 根据阶梯上移 (trailing)",
        "trailing_ladder": {
            88: 85,   # 触及 88 → 止损升到 85 (保本区)
            90: 87,   # 触及 90 → 止损升到 87
            92: 89,   # 触及 92 → 止损升到 89 (锁定保本)
            95: 92,   # 触及 95 → 止损升到 92
            98: 95,   # 触及 98 → 止损升到 95
        },
    },
    {
        "symbol": "3690.HK",
        "trigger_price": None,  # 时间触发
        "action": "force_sell 100股 (全清)",
        "direction": "time",
        "level": "meituan_time_stop",
        "trigger_date": "2026-05-12",
        "notes": "Q1 财报 5/15 前 3 天强制清仓, 避免财报双向风险",
    },
    # OKLO
    {
        "symbol": "OKLO",
        "trigger_price": 90,
        "action": "take_profit 全卖",
        "direction": "up",
        "level": "oklo_target",
    },
    {
        "symbol": "OKLO",
        "trigger_price": 46,
        "action": "stop_loss 全清",
        "direction": "down",
        "level": "oklo_stop",
    },
]


def scan_pending_triggers(current_prices: dict) -> dict:
    """扫描所有 pending 计划是否触发"""
    result = {"triggered": [], "approaching": [], "safe": [], "time_based": []}
    for p in PENDING_PLANS:
        sym = p["symbol"]
        if sym not in current_prices:
            continue
        cur = current_prices[sym]
        trg = p["trigger_price"]
        # 跳过时间触发器 (trigger_price=None)
        if trg is None:
            result["time_based"].append({**p, "current": cur})
            continue
        dist_pct = (cur - trg) / trg * 100

        is_triggered = (
            (p["direction"] == "down" and cur <= trg)
            or (p["direction"] == "up" and cur >= trg)
        )

        if is_triggered:
            result["triggered"].append({**p, "current": cur})
        elif abs(dist_pct) < 3:
            result["approaching"].append({**p, "current": cur, "dist_pct": dist_pct})
        else:
            result["safe"].append({**p, "current": cur, "dist_pct": dist_pct})

    return result


if __name__ == "__main__":
    run_backtest()
