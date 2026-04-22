#!/usr/bin/env python3
"""决策规则系统 CLI — Phase 2 实时决策拦截入口。

用法:
  # 实时检查决策
  python3 rule_cli.py check 2513.HK 870 BUY 100 \\
    [--catalyst] [--stop 825] [--target 985] [--missed-entry] [--rationale "xxx"]

  # 记录实际决策
  python3 rule_cli.py record 2513.HK 870 BUY 100 \\
    --action EXECUTED --rationale "xxx"

  # 查看日志
  python3 rule_cli.py log [--symbol 2513.HK] [--days 30]

  # 生成周报
  python3 rule_cli.py review [--days 7]

  # 扫描 pending triggers (Plan-Execute Gap)
  python3 rule_cli.py scan
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rule_engine import build_context, full_decision_check
from decision_log import (
    add_decision,
    list_decisions,
    update_all_pnl,
    format_weekly_review,
)


# 用户当前持仓分类 (从 memory project_current_holdings.md 同步)
HOLDINGS_CLASSIFICATION = {
    "0100.HK": "短线",
    "2513.HK": "短线",  # 若新建仓则归短线
    "9992.HK": "长线",  # 段永平跟随
    "3081.HK": "对冲",  # 降息预期
    "3690.HK": "短线",
    "SNDK": "短线",
    "OKLO": "短线",  # moonshot
}


def cmd_check(args):
    """实时检查决策"""
    ctx = build_context(
        symbol=args.symbol,
        action=args.action.upper(),
        price=args.price,
        quantity=args.quantity,
        has_catalyst_t7=args.catalyst,
        catalyst_desc=args.catalyst_desc or "",
        post_missed_entry=args.missed_entry,
        position_size_pct=args.position_size,
        rationale=args.rationale or "",
    )

    report = full_decision_check(
        ctx,
        target=args.target,
        stop=args.stop,
        holdings_classification=HOLDINGS_CLASSIFICATION,
    )

    # 格式化输出
    print("=" * 70)
    print(f"决策检查: {args.action.upper()} {args.symbol} {args.quantity} 股 @ ${args.price}")
    print("=" * 70)

    ctx_data = report["context"]
    print(f"\n📊 自动构建 Context:")
    print(f"  MA5: ${ctx_data['ma5']} | MA20: ${ctx_data['ma20']} (偏离 {ctx_data['ma20_dev_pct']:+.1f}%)")
    print(f"  RSI(14): {ctx_data['rsi_14']} | 量能比: {ctx_data['volume_vs_avg']}x")
    print(f"  板块 5日趋势: {ctx_data['sector_trend_5d']:+.2f}%")
    print(f"  相对强势排名: {ctx_data['relative_strength']:.2f} (1.0=最强)")
    print(f"  距突破日: {ctx_data['day_since_breakout']} 日")

    # Gatekeeper 5
    gk = report["rules"].get("gatekeeper_5", {})
    if gk.get("applicable"):
        print(f"\n🚪 Gatekeeper 5 规则: {gk['verdict']} ({gk['score']}/5)")
        for name, passed in gk["rules"].items():
            icon = "✅" if passed else "❌"
            print(f"  {icon} {name}")
        if gk["failed"]:
            print(f"  失败规则: {', '.join(gk['failed'])}")

    # R:R
    rr = report["rules"].get("rr_threshold", {})
    if rr.get("applicable"):
        print(f"\n⚖️  R:R 铁律: {rr['verdict']}")
        print(f"  上行 ${rr['upside']:.2f} | 下行 ${rr['downside']:.2f} | R:R {rr['rr']:.2f}:1")

    # Classification
    pc = report["rules"].get("position_classification", {})
    if pc.get("applicable"):
        print(f"\n📋 Position Classification: {pc['classification']}")
        print(f"  适用规则: {', '.join(pc['rules_to_apply'])}")
    elif pc.get("suggestion"):
        print(f"\n⚠️  Position Classification: {pc['reason']}")

    # Fee
    fee = report["rules"].get("fee_impact", {})
    if fee:
        print(f"\n💰 手续费: HK${fee['fee']:.0f} ({fee['pct']:.2f}%) {fee['warning']}")

    # Verdict
    print(f"\n{'='*70}")
    v = report["verdict"]
    if v == "APPROVED" or v.startswith("APPROVED"):
        print(f"🟢 综合判定: {v}")
    elif v == "REJECT":
        print(f"🔴 综合判定: {v}")
        print("   建议不执行此交易, 或补足缺失条件再评估")
    else:
        print(f"🟡 综合判定: {v}")
    print("=" * 70)

    # 记录 (如果 --record)
    if args.record:
        did = add_decision(
            symbol=args.symbol,
            action=args.action.upper(),
            price=args.price,
            quantity=args.quantity,
            rule_verdict=v,
            rule_score=gk.get("score", 0) if gk.get("applicable") else "N/A",
            user_action="PENDING",
            rationale=args.rationale or "",
            rule_report=report,
        )
        print(f"\n💾 已记录为决策 ID: {did} (待补充 user_action)")

    return report


def cmd_record(args):
    """记录实际执行的决策"""
    did = add_decision(
        symbol=args.symbol,
        action=args.action.upper(),
        price=args.price,
        quantity=args.quantity,
        rule_verdict=args.verdict or "MANUAL",
        rule_score=args.score or "N/A",
        user_action=args.user_action.upper(),
        rationale=args.rationale or "",
    )
    print(f"✅ 决策已记录 ID: {did}")
    print(f"  {args.action.upper()} {args.symbol} {args.quantity} 股 @ ${args.price}")
    print(f"  User action: {args.user_action.upper()}")


def cmd_log(args):
    """列出决策日志"""
    decisions = list_decisions(
        symbol=args.symbol,
        since_days=args.days,
        user_action=args.user_action.upper() if args.user_action else None,
    )
    if not decisions:
        print(f"过去 {args.days} 天无决策记录")
        return
    print(f"\n过去 {args.days} 天决策 ({len(decisions)} 条):")
    print("-" * 100)
    print(f"{'ID':<10} {'日期':<17} {'标的':<10} {'动作':<6} {'价格':<10} {'规则':<10} {'用户':<15} {'7日PnL':<10}")
    print("-" * 100)
    for d in decisions:
        pnl = f"${d.get('pnl_7d'):.0f}" if d.get('pnl_7d') is not None else "--"
        print(f"{d['id']:<10} {d['date'][:16]:<17} {d['symbol']:<10} "
              f"{d['action']:<6} ${d['price']:<9.2f} {d['rule_verdict']:<10} "
              f"{d['user_action']:<15} {pnl:<10}")


def cmd_review(args):
    """生成周报"""
    update_all_pnl()
    print(format_weekly_review(args.days))


def cmd_scan(args):
    """扫描 pending triggers (复用 rule_backtest.py)"""
    from rule_backtest import scan_pending_triggers
    import csv

    # 读最新价
    csv_path = Path(__file__).parent / "data" / "daily.csv"
    latest_prices = {}
    if csv_path.exists():
        symbol_latest = {}
        with open(csv_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sym = row["symbol"]
                if sym not in symbol_latest or row["date"] > symbol_latest[sym]["date"]:
                    symbol_latest[sym] = row
        for sym, row in symbol_latest.items():
            try:
                latest_prices[sym] = float(row["close"])
            except (ValueError, KeyError):
                continue

    result = scan_pending_triggers(latest_prices)

    print("=" * 70)
    print("Plan-Execute Gap 扫描")
    print("=" * 70)

    if result["triggered"]:
        print("\n🚨 已触发:")
        for p in result["triggered"]:
            print(f"  {p['symbol']} @{p['current']} → {p['action']} [{p['level']}]")

    if result["approaching"]:
        print(f"\n⚠️  接近触发 (<3%):")
        for p in result["approaching"]:
            arrow = "↓" if p["direction"] == "down" else "↑"
            print(f"  {p['symbol']} 现 {p['current']} → 目标 {p['trigger_price']} {arrow} "
                  f"距 {abs(p['dist_pct']):.2f}% [{p['level']}]")

    print(f"\n✅ 安全区: {len(result['safe'])} 项")
    for p in result["safe"]:
        arrow = "↓" if p["direction"] == "down" else "↑"
        print(f"  {p['symbol']} 现 {p['current']} → {p['trigger_price']} {arrow} "
              f"距 {abs(p['dist_pct']):.1f}%")


# ------------------------------------------------------------------ #
# Argparse
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(description="决策规则系统 CLI (Phase 2)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # check
    p_check = sub.add_parser("check", help="实时检查决策")
    p_check.add_argument("symbol")
    p_check.add_argument("price", type=float)
    p_check.add_argument("action", choices=["BUY", "SELL", "ADD", "REDUCE",
                                              "buy", "sell", "add", "reduce"])
    p_check.add_argument("quantity", type=int)
    p_check.add_argument("--catalyst", action="store_true", help="T+7 有硬催化")
    p_check.add_argument("--catalyst-desc", default="")
    p_check.add_argument("--missed-entry", action="store_true", help="错过主线入场")
    p_check.add_argument("--position-size", type=float, default=0.3)
    p_check.add_argument("--target", type=float, help="目标价")
    p_check.add_argument("--stop", type=float, help="止损价")
    p_check.add_argument("--rationale", default="")
    p_check.add_argument("--record", action="store_true", help="记录决策到日志")
    p_check.set_defaults(func=cmd_check)

    # record
    p_rec = sub.add_parser("record", help="记录实际执行决策")
    p_rec.add_argument("symbol")
    p_rec.add_argument("price", type=float)
    p_rec.add_argument("action")
    p_rec.add_argument("quantity", type=int)
    p_rec.add_argument("--user-action",
                       choices=["EXECUTED", "OVERRIDE_REJECT", "OVERRIDE_BUY", "SKIPPED",
                                "executed", "override_reject", "override_buy", "skipped"],
                       required=True)
    p_rec.add_argument("--verdict", help="规则判定 BUY/REJECT")
    p_rec.add_argument("--score", help="规则得分 X/5")
    p_rec.add_argument("--rationale", default="")
    p_rec.set_defaults(func=cmd_record)

    # log
    p_log = sub.add_parser("log", help="列出决策日志")
    p_log.add_argument("--symbol", help="筛选标的")
    p_log.add_argument("--days", type=int, default=30)
    p_log.add_argument("--user-action", help="筛选 user action")
    p_log.set_defaults(func=cmd_log)

    # review
    p_rev = sub.add_parser("review", help="生成周报")
    p_rev.add_argument("--days", type=int, default=7)
    p_rev.set_defaults(func=cmd_review)

    # scan
    p_scan = sub.add_parser("scan", help="扫描 pending triggers")
    p_scan.set_defaults(func=cmd_scan)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
