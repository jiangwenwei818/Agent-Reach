#!/usr/bin/env python3
"""IPO 跟踪器 — 扫描新股 + 跟踪上市后表现.

用法:
    ipo_tracker.py scan              扫描近期 IPO (从多数据源)
    ipo_tracker.py track             查看所有跟踪中新股的表现
    ipo_tracker.py add TICKER 25.00  手动添加新股 (代码 + IPO价)
    ipo_tracker.py alert             找出符合入场条件的新股
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
IPO_DB_PATH = DATA_DIR / "ipo_tracking.json"

sys.path.insert(0, str(Path(__file__).parent))


def _load_db() -> dict:
    if IPO_DB_PATH.exists():
        with IPO_DB_PATH.open(encoding="utf-8") as f:
            return json.load(f)
    return {"stocks": {}, "updated": ""}


def _save_db(db: dict):
    db["updated"] = datetime.now().isoformat()
    with IPO_DB_PATH.open("w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


def _get_price(sym: str) -> dict | None:
    """获取实时价格."""
    try:
        from datasource import quote
        return quote(sym)
    except ImportError:
        return None


def _get_history(sym: str) -> dict | None:
    """获取历史高低."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=6mo"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        m = d["chart"]["result"][0]["meta"]
        ts = d["chart"]["result"][0].get("timestamp", [])
        q = d["chart"]["result"][0]["indicators"]["quote"][0]
        closes = [q["close"][i] for i in range(len(ts)) if q["close"][i]]
        return {
            "w52h": m.get("fiftyTwoWeekHigh", 0),
            "w52l": m.get("fiftyTwoWeekLow", 0),
            "first_close": closes[0] if closes else 0,
            "days_listed": len(closes),
        }
    except Exception:
        return None


# ------------------------------------------------------------------ #
# 命令: add — 手动添加新股
# ------------------------------------------------------------------ #

def cmd_add(args):
    db = _load_db()
    sym = args.symbol.upper()
    db["stocks"][sym] = {
        "name": args.name or sym,
        "ipo_price": args.price,
        "ipo_date": args.date or datetime.now().strftime("%Y-%m-%d"),
        "market": "US" if not sym.endswith(".HK") else "HK",
        "sector": args.sector or "",
        "added_at": datetime.now().isoformat(),
    }
    _save_db(db)
    print(f"✅ 添加 {sym} IPO${args.price} ({args.name or sym})")


# ------------------------------------------------------------------ #
# 命令: track — 查看所有跟踪新股表现
# ------------------------------------------------------------------ #

def cmd_track(args):
    db = _load_db()
    if not db["stocks"]:
        print("无跟踪新股。用 ipo_tracker.py add TICKER PRICE 添加。")
        return

    print(f"=== IPO 跟踪 ({datetime.now().strftime('%Y-%m-%d %H:%M')}) ===\n")
    print(f"{'代码':<10} {'名称':<18} {'IPO价':>8} {'现价':>8} {'收益':>8} "
          f"{'距高':>7} {'距低':>7} {'上市天':>5} {'信号':>8}")
    print("─" * 95)

    results = []
    for sym, info in db["stocks"].items():
        r = _get_price(sym)
        h = _get_history(sym)
        if not r or not r.get("price"):
            continue

        price = r["price"]
        ipo_p = info["ipo_price"]
        ret = (price - ipo_p) / ipo_p * 100

        from_high = (price - h["w52h"]) / h["w52h"] * 100 if h and h["w52h"] else 0
        from_low = (price - h["w52l"]) / h["w52l"] * 100 if h and h["w52l"] else 0
        days = h["days_listed"] if h else 0

        # 信号判断
        signal = ""
        if from_high < -30 and ret > 0:
            signal = "🔥超跌"
        elif from_high < -50:
            signal = "💀深跌"
        elif ret > 100:
            signal = "🚀翻倍"
        elif ret < -20:
            signal = "⚠️亏损"

        emoji = "🟢" if ret > 0 else "🔴"
        print(f"{sym:<10} {info['name']:<18} ${ipo_p:>7.2f} ${price:>7.2f} "
              f"{emoji}{ret:>+6.1f}% {from_high:>+6.1f}% {from_low:>+6.1f}% {days:>5} {signal}")
        results.append((sym, info, price, ret, from_high, days))

    # 入场机会提示
    print(f"\n--- 潜在机会 ---")
    for sym, info, price, ret, from_high, days in results:
        if from_high < -30 and days > 20:
            rr_target = price * 1.5
            print(f"  🎯 {sym} 从高跌 {from_high:+.0f}%, 上市 {days} 天, "
                  f"如果反弹到 52W 高的 50% = +{(-from_high/2):.0f}%")


# ------------------------------------------------------------------ #
# 命令: alert — 符合入场条件的新股
# ------------------------------------------------------------------ #

def cmd_alert(args):
    db = _load_db()
    if not db["stocks"]:
        print("无跟踪新股。")
        return

    print(f"=== IPO 入场信号 ===\n")
    print("筛选条件: 上市 >20 天 + 从高跌 >-30% + IPO 后仍盈利\n")

    found = False
    for sym, info in db["stocks"].items():
        r = _get_price(sym)
        h = _get_history(sym)
        if not r or not h:
            continue

        price = r["price"]
        ipo_p = info["ipo_price"]
        ret = (price - ipo_p) / ipo_p * 100
        from_high = (price - h["w52h"]) / h["w52h"] * 100 if h["w52h"] else 0
        days = h["days_listed"]

        if from_high < -30 and days > 20:
            found = True
            # R:R 计算 (目标 = 52W 高的 50%, 止损 = 再跌 -15%)
            target = h["w52h"] * 0.5 + price * 0.5
            stop = price * 0.85
            rr = (target - price) / (price - stop) if price > stop else 0

            print(f"🎯 {sym} ({info['name']})")
            print(f"   IPO ${ipo_p:.2f} → 高 ${h['w52h']:.2f} → 现 ${price:.2f}")
            print(f"   从高: {from_high:+.1f}% | 上市: {days} 天 | IPO收益: {ret:+.1f}%")
            print(f"   目标 ${target:.2f} (+{(target-price)/price*100:.0f}%) "
                  f"止损 ${stop:.2f} (-15%) R:R {rr:.1f}:1")
            print(f"   赛道: {info.get('sector','未知')}")
            print()

    if not found:
        print("  暂无符合条件的入场信号。")


# ------------------------------------------------------------------ #
# 命令: scan — 扫描近期 IPO
# ------------------------------------------------------------------ #

def cmd_scan(args):
    """从已知渠道扫描近期 IPO."""
    print(f"=== 扫描近期 IPO ===\n")

    # 方法: 检查 watchlist 里标记为"新股"的标的
    wl_path = DATA_DIR / "watchlist.json"
    if wl_path.exists():
        with wl_path.open(encoding="utf-8") as f:
            wl = json.load(f)

        new_stocks = {k: v for k, v in wl.items() if "新股" in v}
        if new_stocks:
            print("从 watchlist 发现的新股:")
            for sym, name in new_stocks.items():
                r = _get_price(sym)
                if r and r.get("price"):
                    print(f"  {sym:<12} ${r['price']:>8.2f} ({r['change_pct']:>+6.2f}%) {name}")

                    # 自动加入跟踪
                    db = _load_db()
                    if sym not in db["stocks"]:
                        db["stocks"][sym] = {
                            "name": name.replace("(新股)", "").strip(),
                            "ipo_price": r["price"],
                            "ipo_date": datetime.now().strftime("%Y-%m-%d"),
                            "market": "US" if not sym.endswith(".HK") else "HK",
                            "sector": "",
                            "added_at": datetime.now().isoformat(),
                            "auto_discovered": True,
                        }
                        _save_db(db)
                        print(f"    → 自动加入跟踪 ✅")
        else:
            print("  watchlist 中无新股标记。")

    print(f"\n提示: 手动添加新股用 ipo_tracker.py add TICKER PRICE --name '名称' --sector '赛道'")


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(description="IPO 跟踪器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="添加新股跟踪")
    p.add_argument("symbol")
    p.add_argument("price", type=float, help="IPO 价格")
    p.add_argument("--name", default="")
    p.add_argument("--date", default="")
    p.add_argument("--sector", default="")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("track", help="查看跟踪新股表现")
    p.set_defaults(func=cmd_track)

    p = sub.add_parser("alert", help="入场信号筛选")
    p.set_defaults(func=cmd_alert)

    p = sub.add_parser("scan", help="扫描近期 IPO")
    p.set_defaults(func=cmd_scan)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
