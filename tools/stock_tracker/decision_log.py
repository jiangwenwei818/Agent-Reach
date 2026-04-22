#!/usr/bin/env python3
"""决策日志管理 — 记录每笔决策 + 规则判定 + 事后 PnL 跟踪。

Phase 2 核心: 积累决策样本, 为 Phase 3 规则动态调整提供数据。
"""

from __future__ import annotations

import csv
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).parent / "data"
LOG_PATH = DATA_DIR / "decision_log.json"
CSV_PATH = DATA_DIR / "daily.csv"


# ------------------------------------------------------------------ #
# 决策日志 CRUD
# ------------------------------------------------------------------ #

def _load_log() -> dict:
    if not LOG_PATH.exists():
        return {"decisions": [], "created_at": datetime.now().isoformat()}
    with open(LOG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _save_log(data: dict):
    data["updated_at"] = datetime.now().isoformat()
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def add_decision(
    symbol: str,
    action: str,
    price: float,
    quantity: int,
    rule_verdict: str,
    rule_score: str,
    user_action: str,  # EXECUTED / OVERRIDE_REJECT / OVERRIDE_BUY / SKIPPED
    rationale: str = "",
    rule_report: dict | None = None,
) -> str:
    """记录一笔决策, 返回 decision_id"""
    data = _load_log()
    did = str(uuid.uuid4())[:8]
    entry = {
        "id": did,
        "date": datetime.now().isoformat(),
        "symbol": symbol,
        "action": action,
        "price": price,
        "quantity": quantity,
        "rule_verdict": rule_verdict,
        "rule_score": rule_score,
        "user_action": user_action,
        "rationale": rationale,
        "rule_report": rule_report,
        "pnl_7d": None,
        "pnl_30d": None,
        "hindsight_optimal": None,
    }
    data["decisions"].append(entry)
    _save_log(data)
    return did


def list_decisions(
    symbol: str | None = None,
    since_days: int = 30,
    user_action: str | None = None,
) -> list[dict]:
    data = _load_log()
    since = datetime.now() - timedelta(days=since_days)
    result = []
    for d in data["decisions"]:
        dt = datetime.fromisoformat(d["date"])
        if dt < since:
            continue
        if symbol and d["symbol"] != symbol:
            continue
        if user_action and d["user_action"] != user_action:
            continue
        result.append(d)
    return result


def get_decision(did: str) -> dict | None:
    data = _load_log()
    for d in data["decisions"]:
        if d["id"] == did:
            return d
    return None


# ------------------------------------------------------------------ #
# PnL 跟踪 (事后计算)
# ------------------------------------------------------------------ #

def _load_latest_price(symbol: str, on_date: str | None = None) -> float | None:
    """从 daily.csv 读取指定日期或最新价格"""
    if not CSV_PATH.exists():
        return None
    latest_bar = None
    for row in _csv_rows(symbol):
        if on_date and row["date"] > on_date:
            break
        latest_bar = row
    if latest_bar is None:
        return None
    try:
        return float(latest_bar["close"])
    except (ValueError, TypeError):
        return None


def _csv_rows(symbol: str):
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["symbol"] == symbol:
                yield row


def update_pnl(did: str):
    """计算并更新某笔决策的事后 PnL"""
    data = _load_log()
    for d in data["decisions"]:
        if d["id"] != did:
            continue
        decision_date = datetime.fromisoformat(d["date"]).date()
        days_since = (datetime.now().date() - decision_date).days
        if d.get("user_action") == "SKIPPED":
            # 跳过的决策,不计 PnL,但可以计 "会赚多少" (机会成本)
            current = _load_latest_price(d["symbol"])
            if current:
                d["hindsight_optimal"] = round((current - d["price"]) * d["quantity"], 2)
        elif d.get("user_action") in ("EXECUTED", "OVERRIDE_BUY"):
            # 实际执行的交易, 计当前价格浮动
            current = _load_latest_price(d["symbol"])
            if current and days_since >= 7 and d.get("pnl_7d") is None:
                d["pnl_7d"] = round((current - d["price"]) * d["quantity"], 2)
            if current and days_since >= 30 and d.get("pnl_30d") is None:
                d["pnl_30d"] = round((current - d["price"]) * d["quantity"], 2)
        break
    _save_log(data)


def update_all_pnl():
    """批量更新所有决策的 PnL"""
    data = _load_log()
    for d in data["decisions"]:
        update_pnl(d["id"])


# ------------------------------------------------------------------ #
# 周报 / 统计
# ------------------------------------------------------------------ #

def weekly_review(days: int = 7) -> dict:
    """生成指定天数周报"""
    decisions = list_decisions(since_days=days)
    if not decisions:
        return {"period_days": days, "count": 0, "message": "无决策样本"}

    # 分类统计
    stats = {
        "period_days": days,
        "count": len(decisions),
        "by_verdict": {},
        "by_user_action": {},
        "executed_pnl": 0,
        "skipped_hindsight": 0,
        "followed_rule_count": 0,
        "overrode_rule_count": 0,
    }

    for d in decisions:
        v = d.get("rule_verdict", "UNKNOWN")
        stats["by_verdict"][v] = stats["by_verdict"].get(v, 0) + 1
        ua = d.get("user_action", "UNKNOWN")
        stats["by_user_action"][ua] = stats["by_user_action"].get(ua, 0) + 1

        # 规则遵从率
        verdict_is_buy = v in ("BUY", "APPROVED")
        action_is_exec = ua in ("EXECUTED", "OVERRIDE_BUY")
        if verdict_is_buy == action_is_exec:
            stats["followed_rule_count"] += 1
        else:
            stats["overrode_rule_count"] += 1

        # PnL
        if d.get("pnl_7d") is not None:
            stats["executed_pnl"] += d["pnl_7d"]
        if d.get("hindsight_optimal") is not None and ua == "SKIPPED":
            stats["skipped_hindsight"] += d["hindsight_optimal"]

    stats["followed_rate"] = (
        stats["followed_rule_count"] / stats["count"] if stats["count"] else 0
    )

    return stats


def format_weekly_review(days: int = 7) -> str:
    stats = weekly_review(days)
    if stats["count"] == 0:
        return f"过去 {days} 天无决策记录\n"

    lines = []
    lines.append("=" * 60)
    lines.append(f"规则系统周报 ({days} 天)")
    lines.append("=" * 60)
    lines.append(f"\n总决策数: {stats['count']}")
    lines.append(f"遵从规则: {stats['followed_rule_count']}/{stats['count']} ({stats['followed_rate']*100:.0f}%)")
    lines.append(f"Override 规则: {stats['overrode_rule_count']}")
    lines.append(f"\n判定分布:")
    for v, c in stats["by_verdict"].items():
        lines.append(f"  {v}: {c}")
    lines.append(f"\n执行分布:")
    for a, c in stats["by_user_action"].items():
        lines.append(f"  {a}: {c}")
    lines.append(f"\n实际执行 7日 PnL: HK${stats['executed_pnl']:+,.0f}")
    lines.append(f"跳过机会成本: HK${stats['skipped_hindsight']:+,.0f} (若当时执行)")

    return "\n".join(lines)


# ------------------------------------------------------------------ #
# CLI entrypoint
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python3 decision_log.py [list|review|update]")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "list":
        for d in list_decisions(since_days=30):
            print(f"{d['date'][:16]} {d['symbol']:<10} {d['action']:<6} @{d['price']:<8} "
                  f"{d['rule_verdict']:<10} {d['user_action']:<15} pnl_7d={d.get('pnl_7d')}")
    elif cmd == "review":
        print(format_weekly_review(7))
    elif cmd == "update":
        update_all_pnl()
        print("PnL updated")
    else:
        print(f"未知命令: {cmd}")
