#!/usr/bin/env python3
"""全市场扫描器 — 通过 TradingView API 扫描美股/港股异常信号.

部署在海外服务器 (Lightsail 首尔), 本地被墙无法访问 TradingView.

用法:
    market_scanner.py us          美股异常信号
    market_scanner.py hk          港股异常信号
    market_scanner.py ipo         新股信号 (上市<180天+超跌)
    market_scanner.py all         全部扫描
    market_scanner.py oil         原油+宏观快报

输出: 控制台 + 飞书推送 (如配置了 webhook)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

TV_URL = "https://scanner.tradingview.com/america/scan"
TV_URL_HK = "https://scanner.tradingview.com/hongkong/scan"

# 数据存储
try:
    from datastore import db as _db
except ImportError:
    _db = None


def _tv_scan(url: str, payload: dict, timeout: int = 30) -> list[dict]:
    """调用 TradingView screener API."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        d = json.loads(resp.read())
        return d.get("data", [])
    except Exception as e:
        print(f"[扫描] API 错误: {e}", file=sys.stderr)
        return []


def _send_feishu(title: str, content: str):
    """飞书 webhook 推送."""
    webhook = os.environ.get("FEISHU_WEBHOOK", "")
    if not webhook:
        cfg_path = Path(__file__).parent / "data" / "alert_config.json"
        if cfg_path.exists():
            with cfg_path.open() as f:
                webhook = json.load(f).get("feishu_webhook", "")
    if not webhook:
        return

    body = json.dumps({
        "msg_type": "interactive",
        "card": {
            "header": {"title": {"tag": "plain_text", "content": title}},
            "elements": [{"tag": "markdown", "content": content}],
        },
    }).encode()
    req = urllib.request.Request(webhook, data=body,
                                headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass


# ------------------------------------------------------------------ #
# 美股扫描
# ------------------------------------------------------------------ #

def scan_us():
    """美股异常信号: 涨>5% + 跌>5% + 市值>$5B."""
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"**美股异常信号** ({now})\n"]

    # 涨幅 Top
    data = _tv_scan(TV_URL, {
        "columns": ["name", "close", "change", "market_cap_basic", "Perf.W", "volume"],
        "filter": [
            {"left": "market_cap_basic", "operation": "greater", "right": 5e9},
            {"left": "change", "operation": "greater", "right": 5},
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
        ],
        "sort": {"sortBy": "change", "sortOrder": "desc"},
        "range": [0, 15],
        "markets": ["america"],
    })

    if data:
        lines.append("🔥 **涨幅 >5% (市值>$5B)**")
        for item in data:
            s = item["s"].split(":")[-1]
            r = item["d"]
            lines.append(f"  {s:<8} {(r[0] or '')[:16]:<16} ${r[1] or 0:>8.2f} "
                        f"{r[2] or 0:>+6.2f}%  市值${(r[3] or 0)/1e9:.0f}B")

    # 跌幅 Top
    data2 = _tv_scan(TV_URL, {
        "columns": ["name", "close", "change", "market_cap_basic", "Perf.W"],
        "filter": [
            {"left": "market_cap_basic", "operation": "greater", "right": 5e9},
            {"left": "change", "operation": "less", "right": -5},
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
        ],
        "sort": {"sortBy": "change", "sortOrder": "asc"},
        "range": [0, 15],
        "markets": ["america"],
    })

    if data2:
        lines.append("\n💀 **跌幅 >5% (市值>$5B)**")
        for item in data2:
            s = item["s"].split(":")[-1]
            r = item["d"]
            lines.append(f"  {s:<8} {(r[0] or '')[:16]:<16} ${r[1] or 0:>8.2f} "
                        f"{r[2] or 0:>+6.2f}%  市值${(r[3] or 0)/1e9:.0f}B")

    output = "\n".join(lines)
    print(output)
    if data or data2:
        _send_feishu("📊 美股异常信号", output)
    # 存入数据库
    if _db:
        for item in (data or []) + (data2 or []):
            r = item["d"]
            _db.save_scan("us", [{
                "symbol": item["s"].split(":")[-1], "name": r[0] or "",
                "price": r[1] or 0, "change_pct": r[2] or 0,
                "mcap": r[3] or 0, "week_pct": (r[4] or 0)*100,
                "signal": "涨>5%" if (r[2] or 0) > 0 else "跌>5%",
            }])
    return output


# ------------------------------------------------------------------ #
# 港股扫描
# ------------------------------------------------------------------ #

def scan_hk():
    """港股异常信号."""
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"**港股异常信号** ({now})\n"]

    for label, op, order in [("🔥 涨幅 >3%", "greater", "desc"),
                              ("💀 跌幅 >3%", "less", "asc")]:
        threshold = 3 if "涨" in label else -3
        data = _tv_scan(TV_URL_HK, {
            "columns": ["name", "close", "change", "market_cap_basic", "Perf.W"],
            "filter": [
                {"left": "market_cap_basic", "operation": "greater", "right": 5e9},
                {"left": "change", "operation": op, "right": threshold},
            ],
            "sort": {"sortBy": "change", "sortOrder": order},
            "range": [0, 15],
            "markets": ["hongkong"],
        })

        if data:
            lines.append(f"{label} (市值>HK$5B)")
            for item in data:
                s = item["s"].split(":")[-1]
                r = item["d"]
                lines.append(f"  {s:<8} {(r[0] or '')[:16]:<16} ${r[1] or 0:>8.2f} "
                            f"{r[2] or 0:>+6.2f}%")
            lines.append("")

    output = "\n".join(lines)
    print(output)
    _send_feishu("📊 港股异常信号", output)
    return output


# ------------------------------------------------------------------ #
# 新股 / IPO 信号
# ------------------------------------------------------------------ #

def scan_ipo():
    """新股信号: 近期 IPO + 超跌反弹机会."""
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"**IPO 新股信号** ({now})\n"]

    # 月涨幅 Top (可能是新股爆发)
    data = _tv_scan(TV_URL, {
        "columns": ["name", "close", "change", "market_cap_basic", "Perf.1M", "Perf.3M"],
        "filter": [
            {"left": "market_cap_basic", "operation": "in_range", "right": [1e9, 30e9]},
            {"left": "Perf.1M", "operation": "greater", "right": 0.3},
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
        ],
        "sort": {"sortBy": "Perf.1M", "sortOrder": "desc"},
        "range": [0, 20],
        "markets": ["america"],
    })

    if data:
        lines.append("🚀 **月涨 >30% 中小盘 ($1-30B)**")
        for item in data:
            s = item["s"].split(":")[-1]
            r = item["d"]
            mo = (r[4] or 0) * 100
            m3 = (r[5] or 0) * 100
            lines.append(f"  {s:<8} {(r[0] or '')[:16]:<16} ${r[1] or 0:>8.2f} "
                        f"月{mo:>+6.1f}% 3月{m3:>+6.1f}% 市值${(r[3] or 0)/1e9:.1f}B")

    output = "\n".join(lines)
    print(output)
    _send_feishu("🚀 IPO/新股信号", output)
    return output


# ------------------------------------------------------------------ #
# 原油 + 宏观
# ------------------------------------------------------------------ #

def scan_oil():
    """原油+宏观快报 (用新浪实时)."""
    lines = [f"**原油+宏观** ({datetime.utcnow().strftime('%H:%M UTC')})\n"]

    for code, name in [("hf_CL", "WTI"), ("hf_OIL", "布伦特"), ("hf_GC", "黄金"), ("hf_SI", "白银")]:
        try:
            url = f"https://hq.sinajs.cn/list={code}"
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://finance.sina.com.cn",
            })
            raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
            parts = raw.split('"')[1].split(",")
            if parts[0]:
                price = float(parts[0])
                prev = float(parts[5]) if parts[5] else 0
                chg = (price - prev) / prev * 100 if prev else 0
                w = ""
                if code == "hf_CL":
                    if price > 95: w = " 🚨破$95!"
                    elif price > 85: w = " ✅正常"
                    else: w = " ✅安全"
                lines.append(f"  {name:<6} ${price:>10.2f} ({chg:>+6.2f}%){w}")
        except Exception:
            pass

    output = "\n".join(lines)
    print(output)
    _send_feishu("🛢️ 原油+宏观", output)
    # 存入数据库
    if _db:
        macro = {}
        for code, name in [("hf_CL","wti"),("hf_OIL","brent"),("hf_GC","gold"),("hf_SI","silver")]:
            try:
                url = f"https://hq.sinajs.cn/list={code}"
                req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0","Referer":"https://finance.sina.com.cn"})
                raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
                parts = raw.split('"')[1].split(",")
                if parts[0]: macro[name] = float(parts[0])
            except Exception:
                pass
        if macro:
            _db.save_macro(**macro)
    return output


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(description="全市场扫描器")
    parser.add_argument("mode", choices=["us", "hk", "ipo", "oil", "all"],
                       help="扫描模式")
    args = parser.parse_args()

    if args.mode == "us":
        scan_us()
    elif args.mode == "hk":
        scan_hk()
    elif args.mode == "ipo":
        scan_ipo()
    elif args.mode == "oil":
        scan_oil()
    elif args.mode == "all":
        scan_oil()
        print("\n" + "=" * 60 + "\n")
        scan_us()
        print("\n" + "=" * 60 + "\n")
        scan_hk()
        print("\n" + "=" * 60 + "\n")
        scan_ipo()


if __name__ == "__main__":
    main()
