#!/usr/bin/env python3
"""规则系统周报生成器 — 每周自动跑, 量化规则有效性."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
LOG_PATH = DATA_DIR / "decision_log.json"


def load_log() -> dict:
    if not LOG_PATH.exists():
        return {"decisions": []}
    with open(LOG_PATH, encoding="utf-8") as f:
        return json.load(f)


def categorize_decision(d: dict) -> str:
    """分类决策类型: 规则保护 / 信息缺失 / 心理回避 / 执行成功"""
    rationale = d.get("rationale", "")
    user_action = d.get("user_action", "")
    verdict = d.get("rule_verdict", "")

    if "心理回避" in rationale or "1手" in rationale or "舒适区" in rationale:
        return "🔴 心理回避型错过"
    elif "未识别" in rationale or "未关注" in rationale or "缺失" in rationale:
        return "🔴 信息缺失型错过"
    elif "拒绝" in verdict or verdict == "REJECT":
        if user_action == "SKIPPED":
            return "🟢 规则保护型拒绝"
        else:
            return "⚠️ 规则被 override"
    elif user_action == "EXECUTED":
        return "🟢 规则执行成功"
    else:
        return "⚪ 未分类"


def estimate_opportunity_cost(d: dict) -> float:
    """从 rationale 提取错过的机会成本"""
    rationale = d.get("rationale", "")
    # 简单 regex 提取数字
    import re
    matches = re.findall(r"HK\$([0-9,]+)|(\d+) USD|\$(\d+)", rationale)
    if matches:
        # 取第一个数字
        for m in matches:
            for v in m:
                if v:
                    return float(v.replace(",", ""))
    return 0.0


def generate_report(days: int = 14) -> str:
    """生成回测周报"""
    log = load_log()
    cutoff = datetime.now() - timedelta(days=days)

    decisions = []
    for d in log["decisions"]:
        try:
            dt = datetime.fromisoformat(d["date"])
            if dt >= cutoff:
                decisions.append(d)
        except Exception:
            pass

    if not decisions:
        return f"过去 {days} 天无决策记录"

    # 分类统计
    categories = {}
    total_opportunity = 0
    for d in decisions:
        cat = categorize_decision(d)
        categories.setdefault(cat, []).append(d)
        cost = estimate_opportunity_cost(d)
        total_opportunity += cost

    report = []
    report.append("=" * 70)
    report.append(f"规则系统周报 ({days} 天)")
    report.append("=" * 70)
    report.append(f"\n总决策样本: {len(decisions)}")
    report.append(f"\n按类型分布:")
    for cat, items in sorted(categories.items()):
        report.append(f"  {cat}: {len(items)} 条")

    report.append(f"\n--- 详细决策清单 ---")
    for d in decisions:
        cat = categorize_decision(d)
        report.append(f"\n{cat}")
        report.append(f"  {d['date'][:10]} {d['symbol']} {d['action']} @${d['price']}")
        report.append(f"  规则: {d.get('rule_verdict', 'N/A')}")
        report.append(f"  用户: {d.get('user_action', 'N/A')}")
        rationale = d.get('rationale', '')
        if rationale:
            report.append(f"  事由: {rationale[:120]}")

    # 累计错过成本估算
    report.append(f"\n{'=' * 70}")
    report.append(f"累计学费/机会成本估算")
    report.append(f"{'=' * 70}")

    info_loss_count = len(categories.get("🔴 信息缺失型错过", []))
    psych_loss_count = len(categories.get("🔴 心理回避型错过", []))
    rule_save_count = len(categories.get("🟢 规则保护型拒绝", []))

    report.append(f"\n🔴 信息缺失型: {info_loss_count} 次 (需升级搜索新闻)")
    report.append(f"🔴 心理回避型: {psych_loss_count} 次 (需升级仓位心理)")
    report.append(f"🟢 规则保护型: {rule_save_count} 次 (规则真在工作)")

    # 改进建议
    report.append(f"\n{'=' * 70}")
    report.append(f"系统改进优先级")
    report.append(f"{'=' * 70}")

    if info_loss_count > 0:
        report.append(f"\n🔧 优先级 1: 信息搜索升级")
        report.append(f"  - {info_loss_count} 次信息缺失")
        report.append(f"  - 行动: Pre-Analysis Protocol v2 强制搜外部新闻")
        report.append(f"  - 工具: 财报日历 + 板块新闻订阅")

    if psych_loss_count > 0:
        report.append(f"\n🔧 优先级 2: 心理回避修正")
        report.append(f"  - {psych_loss_count} 次心理回避")
        report.append(f"  - 行动: 港股仓位用占比, 不用心理感受")
        report.append(f"  - 工具: 仓位占比自动计算")

    return "\n".join(report)


def export_to_obsidian():
    """导出周报到 Obsidian Investing Vault"""
    obsidian_dir = Path.home() / "Documents" / "Investing" / "06-Journal"
    if not obsidian_dir.exists():
        return "Obsidian Vault 不存在"

    today = datetime.now().strftime("%Y-%m-%d")
    fname = obsidian_dir / f"{today}-weekly-review.md"

    content = generate_report(7)
    fname.write_text(content, encoding="utf-8")
    return f"已导出到 {fname}"


if __name__ == "__main__":
    print(generate_report(30))
