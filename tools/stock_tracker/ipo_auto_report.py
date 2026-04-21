#!/usr/bin/env python3
"""IPO 自动发现 + 研究 + 推送.

全自动流程:
  1. 扫描近期/即将 IPO (TradingView + 港交所)
  2. 过滤已分析的 (避免重复)
  3. 自动生成研究报告
  4. 推送飞书
  5. 记录已分析

部署: Lightsail cron 每天跑
用法:
    ipo_auto_report.py              扫描+分析+推送 (默认)
    ipo_auto_report.py --dry-run    只扫描不推送
    ipo_auto_report.py --force SYM  强制重新分析指定标的
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"

try:
    from datastore import db as _db
except ImportError:
    _db = None
DATA_DIR.mkdir(exist_ok=True)
ANALYZED_PATH = DATA_DIR / "ipo_analyzed.json"

TV_URL = "https://scanner.tradingview.com/america/scan"
TV_URL_HK = "https://scanner.tradingview.com/hongkong/scan"


def _load_analyzed() -> dict:
    if ANALYZED_PATH.exists():
        with ANALYZED_PATH.open(encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_analyzed(data: dict):
    with ANALYZED_PATH.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _send_feishu(title: str, content: str):
    webhook = os.environ.get("FEISHU_WEBHOOK", "")
    if not webhook:
        cfg_path = DATA_DIR / "alert_config.json"
        if cfg_path.exists():
            with cfg_path.open() as f:
                webhook = json.load(f).get("feishu_webhook", "")
    if not webhook:
        print("[推送] 无飞书 webhook，仅输出到控制台")
        return

    body = json.dumps({
        "msg_type": "interactive",
        "card": {
            "header": {"title": {"tag": "plain_text", "content": title}},
            "elements": [{"tag": "markdown", "content": content[:2000]}],
        },
    }).encode()
    try:
        req = urllib.request.Request(webhook, data=body,
                                    headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        print(f"[推送] 飞书已发送: {title}")
    except Exception as e:
        print(f"[推送] 飞书失败: {e}")


def _tv_scan(url: str, payload: dict) -> list:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=30)
        return json.loads(resp.read()).get("data", [])
    except Exception as e:
        print(f"[扫描] 错误: {e}")
        return []


def _get_price(symbol: str) -> float:
    """简单获取价格."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=5d"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        return d["chart"]["result"][0]["meta"].get("regularMarketPrice", 0) or 0
    except Exception:
        return 0


def _get_history(symbol: str) -> dict:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=6mo"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        m = d["chart"]["result"][0]["meta"]
        ts = d["chart"]["result"][0].get("timestamp", [])
        q = d["chart"]["result"][0]["indicators"]["quote"][0]
        closes = [q["close"][i] for i in range(len(ts)) if q["close"][i]]
        return {
            "price": m.get("regularMarketPrice", 0),
            "w52h": m.get("fiftyTwoWeekHigh", 0),
            "w52l": m.get("fiftyTwoWeekLow", 0),
            "closes": closes,
            "days": len(closes),
        }
    except Exception:
        return {}


# ------------------------------------------------------------------ #
# 发现新股
# ------------------------------------------------------------------ #

def discover_us_ipos() -> list[dict]:
    """从 TradingView 发现美股新股 (上市 <90 天, 市值 >$500M)."""
    # 用"月涨幅极大"作为新股代理信号 (新股通常月涨幅异常)
    data = _tv_scan(TV_URL, {
        "columns": ["name", "close", "change", "market_cap_basic", "Perf.1M", "Perf.3M", "exchange"],
        "filter": [
            {"left": "market_cap_basic", "operation": "in_range", "right": [5e8, 50e9]},
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
        ],
        "sort": {"sortBy": "Perf.1M", "sortOrder": "desc"},
        "range": [0, 30],
        "markets": ["america"],
    })

    results = []
    for item in data:
        sym = item["s"].split(":")[-1]
        r = item["d"]
        mcap = r[3] or 0
        mo = (r[4] or 0) * 100

        # 获取历史天数判断是否新股
        h = _get_history(sym)
        days = h.get("days", 999)

        if days < 90:  # 上市 <90 天
            results.append({
                "symbol": sym,
                "name": r[0] or sym,
                "price": r[1] or 0,
                "change": r[2] or 0,
                "mcap": mcap,
                "month_pct": mo,
                "days_listed": days,
                "market": "US",
                "exchange": r[6] or "",
            })

    return results


def discover_hk_ipos() -> list[dict]:
    """从 TradingView 发现港股新股."""
    data = _tv_scan(TV_URL_HK, {
        "columns": ["name", "close", "change", "market_cap_basic", "Perf.1M"],
        "filter": [
            {"left": "market_cap_basic", "operation": "greater", "right": 1e9},
        ],
        "sort": {"sortBy": "Perf.1M", "sortOrder": "desc"},
        "range": [0, 30],
        "markets": ["hongkong"],
    })

    results = []
    for item in data:
        sym_raw = item["s"].split(":")[-1]
        sym = f"{sym_raw}.HK" if not sym_raw.endswith(".HK") else sym_raw
        r = item["d"]

        h = _get_history(sym)
        days = h.get("days", 999)

        if days < 90:
            results.append({
                "symbol": sym,
                "name": r[0] or sym,
                "price": r[1] or 0,
                "change": r[2] or 0,
                "mcap": r[3] or 0,
                "month_pct": (r[4] or 0) * 100,
                "days_listed": days,
                "market": "HK",
            })

    return results


# ------------------------------------------------------------------ #
# 自动研究报告
# ------------------------------------------------------------------ #

def auto_research(stock: dict) -> str:
    """对单只新股生成快速研究报告."""
    sym = stock["symbol"]
    name = stock["name"]
    price = stock["price"]
    mcap = stock["mcap"]
    days = stock["days_listed"]
    market = stock["market"]

    h = _get_history(sym)
    w52h = h.get("w52h", 0)
    w52l = h.get("w52l", 0)
    from_high = (price - w52h) / w52h * 100 if w52h else 0
    from_low = (price - w52l) / w52l * 100 if w52l else 0

    lines = [
        f"## 🆕 新股发现: {name} ({sym})",
        f"",
        f"**基本信息**",
        f"  市场: {market}",
        f"  当前价: ${price:.2f}",
        f"  市值: ${mcap/1e9:.1f}B",
        f"  上市天数: {days} 天",
        f"  52W 高/低: ${w52h:.2f} / ${w52l:.2f}",
        f"  距 52W 高: {from_high:+.1f}%",
        f"  从 52W 低: {from_low:+.1f}%",
        f"",
    ]

    # 判断信号
    signals = []
    if from_high < -30:
        signals.append(f"🔥 超跌 {from_high:.0f}% (从高位回调)")
    if from_low > 100:
        signals.append(f"🚀 翻倍 +{from_low:.0f}% (从低点)")
    if days < 14:
        signals.append(f"🆕 刚上市 {days} 天 (首周观察期)")
    if mcap > 10e9:
        signals.append(f"💰 大盘新股 ${mcap/1e9:.0f}B")

    if signals:
        lines.append("**信号**")
        for s in signals:
            lines.append(f"  {s}")
        lines.append("")

    # R:R 分析
    if w52h > 0 and price > 0:
        target = w52h * 0.5 + price * 0.5
        stop = price * 0.85
        rr = (target - price) / (price - stop) if price > stop else 0

        lines.append("**R:R 分析**")
        lines.append(f"  目标: ${target:.2f} (+{(target-price)/price*100:.0f}%)")
        lines.append(f"  止损: ${stop:.2f} (-15%)")
        lines.append(f"  R:R: {rr:.1f}:1 {'✅' if rr > 2 else '⚠️'}")
        lines.append("")

    # 评级
    score = 0
    if from_high < -30: score += 2
    if rr > 2: score += 2
    if mcap > 1e9: score += 1

    if score >= 4:
        lines.append("**评级: ⭐⭐⭐⭐ 值得深入研究**")
    elif score >= 2:
        lines.append("**评级: ⭐⭐⭐ 可以观察**")
    else:
        lines.append("**评级: ⭐⭐ 暂不关注**")

    return "\n".join(lines)


# ------------------------------------------------------------------ #
# 主流程
# ------------------------------------------------------------------ #

def run(dry_run: bool = False, force: str = ""):
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    analyzed = _load_analyzed()

    print(f"[{now}] 开始 IPO 自动扫描...\n")

    # 发现新股
    us_ipos = discover_us_ipos()
    hk_ipos = discover_hk_ipos()
    all_ipos = us_ipos + hk_ipos

    print(f"发现 {len(us_ipos)} 只美股新股 + {len(hk_ipos)} 只港股新股\n")

    # 过滤已分析的
    new_ipos = []
    for stock in all_ipos:
        sym = stock["symbol"]
        if force and sym != force.upper():
            continue
        if sym in analyzed and not force:
            continue
        new_ipos.append(stock)

    if not new_ipos:
        print("无新发现的 IPO (全部已分析)")
        return

    print(f"新发现 {len(new_ipos)} 只待分析:\n")

    # 生成报告
    reports = []
    for stock in new_ipos:
        print(f"  分析 {stock['symbol']} ({stock['name']})...")
        report = auto_research(stock)
        reports.append(report)
        print(f"  ✅ 完成\n")

        # 记录已分析
        analyzed[stock["symbol"]] = {
            "name": stock["name"],
            "analyzed_at": datetime.utcnow().isoformat(),
            "price_at_analysis": stock["price"],
            "days_listed": stock["days_listed"],
        }

        # 存入数据库
        if _db:
            _db.save_ipo_report(
                symbol=stock["symbol"], name=stock["name"],
                market=stock["market"], ipo_price=0,
                current_price=stock["price"], report_text=report,
                days_listed=stock["days_listed"],
            )

    # 推送
    full_report = f"# 📋 IPO 自动研究报告\n{now}\n\n" + "\n\n---\n\n".join(reports)

    print("\n" + full_report)

    if not dry_run:
        _send_feishu(f"📋 IPO 研究 ({len(reports)} 只新股)", full_report)
        _save_analyzed(analyzed)
        print(f"\n✅ 已推送 {len(reports)} 份报告 + 记录到已分析库")
    else:
        print(f"\n[dry-run] 未推送，未记录")


def main():
    parser = argparse.ArgumentParser(description="IPO 自动发现+研究+推送")
    parser.add_argument("--dry-run", action="store_true", help="只扫描不推送")
    parser.add_argument("--force", default="", help="强制重新分析指定标的")
    args = parser.parse_args()
    run(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
