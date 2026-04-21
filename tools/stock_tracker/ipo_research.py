#!/usr/bin/env python3
"""IPO 深度研究报告 — 一键生成新股分析.

输入一个即将/刚上市的标的，自动执行:
1. 公司概况
2. A 股对标 + AH 折价
3. 同行对比
4. 打新 8 项 Checklist
5. 暗盘/入场策略
6. R:R 分析
7. 最终评级

用法:
    ipo_research.py 3296.HK --name "华勤技术" --ipo-price 40.18 --a-share 603296.SS --sector "AI ODM"
    ipo_research.py FIG --name "Figma" --ipo-price 116 --sector "SaaS设计"
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def _fetch_chart(symbol: str, range_: str = "3mo") -> dict | None:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range={range_}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        result = d["chart"]["result"][0]
        meta = result["meta"]
        ts = result.get("timestamp", [])
        q = result["indicators"]["quote"][0]
        closes = [q["close"][i] for i in range(len(ts)) if q["close"][i]]
        return {
            "price": meta.get("regularMarketPrice", 0),
            "w52h": meta.get("fiftyTwoWeekHigh", 0),
            "w52l": meta.get("fiftyTwoWeekLow", 0),
            "closes": closes,
            "timestamps": ts,
        }
    except Exception:
        return None


def _get_quote(symbol: str) -> dict | None:
    try:
        from datasource import quote
        return quote(symbol)
    except ImportError:
        return None


def _fetch_website_info(company_name: str) -> str:
    """尝试搜索公司基本信息."""
    # 简化版：返回占位，实际可接入搜索 API
    return f"(需手动查询 {company_name} 官网/招股书)"


# ------------------------------------------------------------------ #
# 报告生成
# ------------------------------------------------------------------ #

def generate_report(
    symbol: str,
    name: str,
    ipo_price: float,
    a_share: str = "",
    sector: str = "",
    lot_size: int = 100,
    peers: list[str] = None,
) -> str:
    """生成完整 IPO 研究报告."""

    report = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # ============================================================
    # 标题
    # ============================================================
    report.append(f"{'='*60}")
    report.append(f"IPO 深度研究报告: {name} ({symbol})")
    report.append(f"生成时间: {now}")
    report.append(f"{'='*60}\n")

    # ============================================================
    # 1. 基本信息
    # ============================================================
    report.append("## 1. 基本信息\n")

    market = "港股" if symbol.endswith(".HK") else "美股"
    entry_fee = ipo_price * lot_size
    currency = "HKD" if market == "港股" else "USD"

    report.append(f"  标的: {name} ({symbol})")
    report.append(f"  市场: {market}")
    report.append(f"  赛道: {sector or '未知'}")
    report.append(f"  招股价: ${ipo_price:.2f}")
    report.append(f"  每手: {lot_size} 股")
    report.append(f"  入场费: ${entry_fee:,.2f} {currency}")

    # 实时价格
    r = _get_quote(symbol)
    current_price = r["price"] if r and r.get("price") else 0
    if current_price > 0:
        vs_ipo = (current_price - ipo_price) / ipo_price * 100
        report.append(f"  当前价: ${current_price:.2f} (vs 招股 {vs_ipo:+.1f}%)")

    report.append("")

    # ============================================================
    # 2. A 股对标 + AH 折价
    # ============================================================
    report.append("## 2. A 股对标 + AH 折价\n")

    if a_share:
        a_data = _fetch_chart(a_share, "1y")
        if a_data:
            a_price = a_data["price"]
            a_w52h = a_data["w52h"]
            a_w52l = a_data["w52l"]
            closes = a_data["closes"]

            rmb_hkd = 1.09
            a_in_hkd = a_price * rmb_hkd
            ah_discount = (ipo_price - a_in_hkd) / a_in_hkd * 100

            yr_chg = (closes[-1] - closes[0]) / closes[0] * 100 if closes else 0
            mo_chg = (closes[-1] - closes[-20]) / closes[-20] * 100 if len(closes) >= 20 else 0

            report.append(f"  A 股代码: {a_share}")
            report.append(f"  A 股当前: ¥{a_price:.2f} (= HK${a_in_hkd:.2f})")
            report.append(f"  A 股 52W 高/低: ¥{a_w52h:.2f} / ¥{a_w52l:.2f}")
            report.append(f"  A 股 1 年涨幅: {yr_chg:+.1f}%")
            report.append(f"  A 股 1 月涨幅: {mo_chg:+.1f}%")
            report.append(f"  ──────────────────")
            report.append(f"  港股招股价: HK${ipo_price:.2f}")
            report.append(f"  AH 折价: {ah_discount:+.1f}%")

            if ah_discount < -30:
                report.append(f"  📊 AH 折价 {ah_discount:.0f}% = 极大折扣，首日涨幅空间充足")
            elif ah_discount < -15:
                report.append(f"  📊 AH 折价 {ah_discount:.0f}% = 正常折扣")
            else:
                report.append(f"  ⚠️ AH 折价仅 {ah_discount:.0f}% = 港股定价偏高")

            # A 股涨幅判断
            if yr_chg > 100:
                report.append(f"  ⚠️ A 股 1 年涨 {yr_chg:.0f}% = 估值可能透支")
            elif yr_chg < 20:
                report.append(f"  ✅ A 股 1 年涨 {yr_chg:.0f}% = 温和，港股有双击空间")
        else:
            report.append(f"  A 股 {a_share} 数据获取失败")
    else:
        report.append("  无 A 股对标 (纯港股/美股 IPO)")

    report.append("")

    # ============================================================
    # 3. 同行对比
    # ============================================================
    report.append("## 3. 同行对比\n")

    if peers:
        report.append(f"  {'代码':<12} {'现价':>8} {'1月':>7} {'3月':>7} {'距52W高':>8}")
        report.append(f"  {'─'*50}")
        for peer in peers:
            pd = _fetch_chart(peer, "3mo")
            if pd:
                p = pd["price"]
                fh = (p - pd["w52h"]) / pd["w52h"] * 100 if pd["w52h"] else 0
                mo = (pd["closes"][-1] - pd["closes"][-20]) / pd["closes"][-20] * 100 if len(pd["closes"]) >= 20 else 0
                m3 = (pd["closes"][-1] - pd["closes"][0]) / pd["closes"][0] * 100 if pd["closes"] else 0
                report.append(f"  {peer:<12} ${p:>7.2f} {mo:>+6.1f}% {m3:>+6.1f}% {fh:>+7.1f}%")
    else:
        report.append("  (未指定同行，跳过)")

    report.append("")

    # ============================================================
    # 4. 打新 8 项 Checklist
    # ============================================================
    report.append("## 4. 打新 8 项 Checklist\n")

    score = 0
    checks = []

    # 1) A 股涨幅 <100%
    if a_share:
        a_data = _fetch_chart(a_share, "1y")
        if a_data and a_data["closes"]:
            yr = (a_data["closes"][-1] - a_data["closes"][0]) / a_data["closes"][0] * 100
            ok = yr < 100
            score += 1 if ok else 0
            checks.append(f"  {'✅' if ok else '❌'} 1. A 股涨幅 <100%: {yr:+.1f}%")
    else:
        checks.append(f"  ⚪ 1. 无 A 股对标")

    # 2) 业务独特性
    has_sector = bool(sector)
    score += 0.5 if has_sector else 0
    checks.append(f"  {'✅' if has_sector else '❓'} 2. 业务独特性: {sector or '未知'}")

    # 3) AI/热门赛道
    ai_related = any(kw in (sector or "").lower() for kw in ["ai", "芯片", "半导体", "能源", "机器人", "消费"])
    score += 1 if ai_related else 0
    checks.append(f"  {'✅' if ai_related else '❌'} 3. AI/热门赛道: {'是' if ai_related else '否'}")

    # 4-6) 需手动确认
    checks.append(f"  ❓ 4. 基石投资者: (需查招股书)")
    checks.append(f"  ❓ 5. 保荐人口碑: (需查招股书)")
    checks.append(f"  ❓ 6. 认购倍数: (招股中待定)")

    # 7) 资金 <30% 总资产 (假设总资产 HK$100K)
    affordable = entry_fee < 30000
    score += 1 if affordable else 0
    checks.append(f"  {'✅' if affordable else '❌'} 7. 入场费可控: ${entry_fee:,.0f} {currency}")

    # 8) 首日 T+0
    score += 1
    checks.append(f"  ✅ 8. 首日 T+0 卖出")

    for c in checks:
        report.append(c)

    report.append(f"\n  评分: {score:.1f}/8 {'→ ✅ 达标，可打' if score >= 5 else '→ ⚠️ 未达标，谨慎'}")
    report.append("")

    # ============================================================
    # 5. 首日涨幅预估 + R:R
    # ============================================================
    report.append("## 5. 首日预估 + R:R 分析\n")

    if a_share:
        a_data = _fetch_chart(a_share, "1y")
        if a_data:
            a_in_hkd = a_data["price"] * 1.09

            # 情景分析
            scenarios = [
                ("涨到 A 股 90%", a_in_hkd * 0.9),
                ("涨到 A 股 70%", a_in_hkd * 0.7),
                ("涨到 A 股 50%", a_in_hkd * 0.5),
                ("平开", ipo_price),
                ("破发 -10%", ipo_price * 0.9),
            ]

            report.append(f"  {'情景':<20} {'价格':>8} {'收益':>8} {'1手盈亏':>10}")
            report.append(f"  {'─'*50}")
            for label, target in scenarios:
                ret = (target - ipo_price) / ipo_price * 100
                pnl = (target - ipo_price) * lot_size
                emoji = "🟢" if pnl > 0 else "🔴"
                report.append(f"  {label:<20} ${target:>7.2f} {ret:>+7.1f}% {emoji}${pnl:>+8.0f}")

    # 暗盘策略
    report.append(f"\n  暗盘策略:")
    report.append(f"  若暗盘涨 +50-80% (${ipo_price*1.5:.2f}-${ipo_price*1.8:.2f}):")
    if a_share and a_data:
        dark_60 = ipo_price * 1.6
        ah_at_dark = (dark_60 - a_in_hkd) / a_in_hkd * 100
        report.append(f"    暗盘 ${dark_60:.2f} vs A 股 HK${a_in_hkd:.2f} = AH 折价 {ah_at_dark:+.1f}%")
        if ah_at_dark < -30:
            report.append(f"    ✅ 暗盘仍有折扣 → 值得暗盘买入")
        else:
            report.append(f"    ⚠️ 暗盘折扣收窄 → 谨慎")

    report.append("")

    # ============================================================
    # 6. 最终评级
    # ============================================================
    report.append("## 6. 最终评级\n")

    # 综合判断
    factors = []
    if a_share and a_data:
        yr = (a_data["closes"][-1] - a_data["closes"][0]) / a_data["closes"][0] * 100 if a_data["closes"] else 0
        ah = (ipo_price - a_data["price"] * 1.09) / (a_data["price"] * 1.09) * 100
        if ah < -30: factors.append("AH 折价大 ✅")
        if yr < 50: factors.append("A 股未透支 ✅")
        if yr > 200: factors.append("A 股已透支 ❌")

    if ai_related: factors.append("AI 赛道 ✅")
    if affordable: factors.append("入场费可控 ✅")
    if score >= 5: factors.append(f"Checklist {score:.0f}/8 ✅")

    for f in factors:
        report.append(f"  {f}")

    # 评级
    if score >= 6 and (not a_share or (a_share and a_data and (ipo_price - a_data["price"] * 1.09) / (a_data["price"] * 1.09) * 100 < -25)):
        rating = "⭐⭐⭐⭐⭐ 强烈推荐打新"
    elif score >= 5:
        rating = "⭐⭐⭐⭐ 推荐打新"
    elif score >= 4:
        rating = "⭐⭐⭐ 可以打新（条件满足）"
    else:
        rating = "⭐⭐ 谨慎（信息不足或条件不达标）"

    report.append(f"\n  📊 综合评级: {rating}")
    report.append(f"\n{'='*60}")

    return "\n".join(report)


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(description="IPO 深度研究报告")
    parser.add_argument("symbol", help="股票代码 (如 3296.HK 或 FIG)")
    parser.add_argument("--name", required=True, help="公司名称")
    parser.add_argument("--ipo-price", type=float, required=True, help="招股价")
    parser.add_argument("--a-share", default="", help="A 股对标代码 (如 603296.SS)")
    parser.add_argument("--sector", default="", help="赛道")
    parser.add_argument("--lot-size", type=int, default=100, help="每手股数")
    parser.add_argument("--peers", nargs="*", default=[], help="同行代码列表")
    parser.add_argument("--output", help="输出文件路径 (不指定则打印)")
    args = parser.parse_args()

    report = generate_report(
        symbol=args.symbol,
        name=args.name,
        ipo_price=args.ipo_price,
        a_share=args.a_share,
        sector=args.sector,
        lot_size=args.lot_size,
        peers=args.peers,
    )

    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"✅ 报告已保存: {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()
