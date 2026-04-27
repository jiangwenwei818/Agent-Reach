#!/usr/bin/env python3
"""组合管理 — 交易记录 + 仓位跟踪 + 浮盈亏计算.

用法:
  portfolio.py buy 0100.HK 20 923 --note "加仓" --strategy contrarian_holding
  portfolio.py sell 0100.HK 20 1000 --note "止盈" --strategy pyramiding
  portfolio.py status
  portfolio.py status --detailed
  portfolio.py pnl
  portfolio.py pnl --symbol 0100.HK
  portfolio.py history
  portfolio.py history --symbol 0100.HK
  portfolio.py cash set HKD 50000
  portfolio.py cash show
  portfolio.py position 0100.HK
  portfolio.py export
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
PORTFOLIO_PATH = DATA_DIR / "portfolio.json"
WATCHLIST_PATH = DATA_DIR / "watchlist.json"

# HKD/USD 汇率 (可通过 config 覆盖)
DEFAULT_HKD_USD = 7.78


# ------------------------------------------------------------------ #
# 数据结构初始化
# ------------------------------------------------------------------ #

def load_portfolio() -> dict:
    if not PORTFOLIO_PATH.exists():
        return {
            "transactions": [],
            "cash": {"HKD": 0.0, "USD": 0.0},
            "config": {"hkd_usd": DEFAULT_HKD_USD},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    with PORTFOLIO_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def save_portfolio(data: dict):
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    with PORTFOLIO_PATH.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_names() -> dict:
    if WATCHLIST_PATH.exists():
        with WATCHLIST_PATH.open(encoding="utf-8") as f:
            return json.load(f)
    return {}


# ------------------------------------------------------------------ #
# 币种判断
# ------------------------------------------------------------------ #

def infer_currency(symbol: str) -> str:
    """港股 .HK 用 HKD, 美股用 USD, 默认 USD."""
    if symbol.endswith(".HK"):
        return "HKD"
    if symbol.endswith(".KS") or symbol.endswith(".KQ"):
        return "KRW"
    if symbol.endswith(".SZ") or symbol.endswith(".SS"):
        return "CNY"
    return "USD"


# ------------------------------------------------------------------ #
# 实时报价
# ------------------------------------------------------------------ #

def fetch_current_prices(symbols: list[str]) -> dict[str, float]:
    """批量获取实时价格. 腾讯优先 + Yahoo 兜底."""
    try:
        from datasource import prices as ds_prices
        return ds_prices(symbols)
    except ImportError:
        pass
    # Fallback: Yahoo
    prices = {}
    for sym in symbols:
        try:
            url = (f"https://query1.finance.yahoo.com/v7/finance/spark"
                   f"?symbols={sym}&range=1d&interval=1d")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
            meta = data["spark"]["result"][0]["response"][0]["meta"]
            prices[sym] = meta.get("regularMarketPrice", 0) or 0
        except Exception as e:
            print(f"  [!] {sym} 价格获取失败: {e}", file=sys.stderr)
            prices[sym] = 0
    return prices


# ------------------------------------------------------------------ #
# 仓位计算 (FIFO)
# ------------------------------------------------------------------ #

def calculate_positions(data: dict) -> dict[str, dict]:
    """
    根据交易历史计算当前持仓, 使用 FIFO (先进先出).
    返回 {symbol: {shares, avg_cost, total_cost, currency, first_date, last_date}}.
    """
    positions = {}

    for txn in data["transactions"]:
        sym = txn["symbol"]
        action = txn["action"]
        qty = txn["quantity"]
        price = txn["price"]
        fees = txn.get("fees", 0)
        currency = txn.get("currency", infer_currency(sym))
        date = txn["date"]

        if sym not in positions:
            positions[sym] = {
                "shares": 0,
                "total_cost": 0.0,
                "currency": currency,
                "first_date": date,
                "last_date": date,
                "realized_pnl": 0.0,
                "lots": [],  # FIFO 批次
            }

        pos = positions[sym]
        pos["last_date"] = date

        if action == "buy":
            pos["shares"] += qty
            pos["total_cost"] += qty * price + fees
            pos["lots"].append({"qty": qty, "price": price, "date": date})
        elif action == "sell":
            # FIFO 消耗
            remaining = qty
            proceeds = qty * price - fees
            cost_sold = 0.0
            while remaining > 0 and pos["lots"]:
                lot = pos["lots"][0]
                take = min(lot["qty"], remaining)
                cost_sold += take * lot["price"]
                lot["qty"] -= take
                remaining -= take
                if lot["qty"] == 0:
                    pos["lots"].pop(0)
            pos["shares"] -= qty
            pos["total_cost"] -= cost_sold
            pos["realized_pnl"] += proceeds - cost_sold

    # 计算 avg_cost
    for sym, pos in positions.items():
        if pos["shares"] > 0:
            pos["avg_cost"] = pos["total_cost"] / pos["shares"]
        else:
            pos["avg_cost"] = 0
    return positions


def get_active_positions(data: dict) -> dict:
    """只返回当前持仓 (shares > 0)."""
    return {s: p for s, p in calculate_positions(data).items() if p["shares"] > 0}


# ------------------------------------------------------------------ #
# 命令实现
# ------------------------------------------------------------------ #

def cmd_buy(args):
    data = load_portfolio()
    currency = args.currency or infer_currency(args.symbol)
    txn = {
        "id": str(uuid.uuid4())[:8],
        "date": args.date or datetime.now(timezone.utc).isoformat(),
        "symbol": args.symbol,
        "action": "buy",
        "quantity": args.quantity,
        "price": args.price,
        "currency": currency,
        "fees": args.fees or 0,
        "note": args.note or "",
        "strategy": args.strategy or "",
    }
    data["transactions"].append(txn)

    # 扣减现金
    cost = args.quantity * args.price + (args.fees or 0)
    if currency in data["cash"]:
        data["cash"][currency] -= cost

    save_portfolio(data)

    name = load_names().get(args.symbol, args.symbol)
    print(f"✅ 买入 {name} ({args.symbol}) {args.quantity} 股 @ {args.price:.2f} {currency}")
    print(f"   成本: {cost:.2f} {currency}")
    if args.note:
        print(f"   备注: {args.note}")
    if args.strategy:
        print(f"   策略: {args.strategy}")


def cmd_sell(args):
    data = load_portfolio()
    positions = get_active_positions(data)
    if args.symbol not in positions:
        print(f"❌ 错误: 未持有 {args.symbol}", file=sys.stderr)
        return 1
    pos = positions[args.symbol]
    if args.quantity > pos["shares"]:
        print(f"❌ 错误: 持仓仅 {pos['shares']} 股, 不能卖出 {args.quantity} 股",
              file=sys.stderr)
        return 1

    currency = args.currency or infer_currency(args.symbol)
    avg_cost = pos["avg_cost"]
    realized = (args.price - avg_cost) * args.quantity - (args.fees or 0)

    txn = {
        "id": str(uuid.uuid4())[:8],
        "date": args.date or datetime.now(timezone.utc).isoformat(),
        "symbol": args.symbol,
        "action": "sell",
        "quantity": args.quantity,
        "price": args.price,
        "currency": currency,
        "fees": args.fees or 0,
        "note": args.note or "",
        "strategy": args.strategy or "",
    }
    data["transactions"].append(txn)

    # 增加现金
    proceeds = args.quantity * args.price - (args.fees or 0)
    if currency in data["cash"]:
        data["cash"][currency] += proceeds

    save_portfolio(data)

    name = load_names().get(args.symbol, args.symbol)
    emoji = "🟢" if realized > 0 else "🔴"
    print(f"✅ 卖出 {name} ({args.symbol}) {args.quantity} 股 @ {args.price:.2f} {currency}")
    print(f"   收回: {proceeds:.2f} {currency}")
    print(f"   已实现 {emoji} {realized:+.2f} {currency} ({realized/(avg_cost*args.quantity)*100:+.2f}%)")


def cmd_status(args):
    data = load_portfolio()
    positions = get_active_positions(data)
    if not positions:
        print("无持仓")
        return

    names = load_names()
    symbols = list(positions.keys())
    print(f"正在拉实时报价 ({len(symbols)} 只)...", file=sys.stderr)
    prices = fetch_current_prices(symbols)

    hkd_usd = data["config"].get("hkd_usd", DEFAULT_HKD_USD)

    print(f"\n=== 持仓 ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')}) ===\n")

    headers = ["标的", "股数", "成本", "现价", "市值", "浮盈亏", "%", "币种"]
    widths = [16, 8, 10, 10, 12, 12, 8, 6]
    fmt = "  ".join(f"{{:{'>'*0}{w}}}" if i == 0 else f"{{:>{w}}}"
                     for i, w in enumerate(widths))

    header_row = " | ".join(h.rjust(w) if i > 0 else h.ljust(w)
                             for i, (h, w) in enumerate(zip(headers, widths)))
    print(header_row)
    print("-" * len(header_row))

    total_pnl_hkd = 0.0
    total_mv_hkd = 0.0

    for sym, pos in positions.items():
        name = names.get(sym, sym)
        shares = pos["shares"]
        avg = pos["avg_cost"]
        curr = pos["currency"]
        price = prices.get(sym, 0)
        mv = price * shares
        pnl = (price - avg) * shares
        pct = (price - avg) / avg * 100 if avg > 0 else 0

        # 换算到 HKD 累计
        rate = hkd_usd if curr == "USD" else 1.0
        total_pnl_hkd += pnl * rate
        total_mv_hkd += mv * rate

        emoji = "🟢" if pnl >= 0 else "🔴"
        row = " | ".join([
            f"{name:<{widths[0]}}",
            f"{shares:>{widths[1]}}",
            f"{avg:>{widths[2]}.2f}",
            f"{price:>{widths[3]}.2f}",
            f"{mv:>{widths[4]}.0f}",
            f"{emoji}{pnl:>+{widths[5]-1}.0f}",
            f"{pct:>+{widths[6]-1}.1f}%",
            f"{curr:>{widths[7]}}",
        ])
        print(row)

        if args.detailed:
            print(f"    首次建仓: {pos['first_date'][:10]}")
            if pos.get("realized_pnl", 0) != 0:
                print(f"    历史已实现: {pos['realized_pnl']:+.0f} {curr}")

    print("-" * len(header_row))
    print(f"\n总市值 (HKD 等值): HK${total_mv_hkd:,.0f}")
    print(f"总浮盈亏 (HKD): {total_pnl_hkd:+,.0f}  "
          f"({total_pnl_hkd/total_mv_hkd*100:+.2f}%)" if total_mv_hkd > 0 else "")

    # 现金
    print(f"\n现金余额:")
    for c, amt in data["cash"].items():
        if amt != 0:
            print(f"  {c}: {amt:,.2f}")


def cmd_pnl(args):
    data = load_portfolio()
    positions = calculate_positions(data)
    names = load_names()

    if args.symbol:
        if args.symbol not in positions:
            print(f"无 {args.symbol} 交易记录")
            return
        pos = positions[args.symbol]
        prices = fetch_current_prices([args.symbol])
        price = prices.get(args.symbol, 0)

        name = names.get(args.symbol, args.symbol)
        print(f"\n=== {name} ({args.symbol}) ===")
        print(f"  当前持仓: {pos['shares']} 股")
        if pos['shares'] > 0:
            print(f"  平均成本: {pos['avg_cost']:.2f} {pos['currency']}")
            print(f"  现价: {price:.2f}")
            unrealized = (price - pos['avg_cost']) * pos['shares']
            print(f"  未实现: {unrealized:+.2f} {pos['currency']}")
        print(f"  已实现: {pos.get('realized_pnl', 0):+.2f} {pos['currency']}")
        return

    # 全部
    symbols = list(positions.keys())
    prices = fetch_current_prices([s for s, p in positions.items()
                                    if p['shares'] > 0]) if symbols else {}

    hkd_usd = data["config"].get("hkd_usd", DEFAULT_HKD_USD)
    total_unrealized = 0.0
    total_realized = 0.0

    print(f"\n=== 盈亏总览 ===\n")
    print(f"{'标的':<16}  {'未实现':>12}  {'已实现':>12}  {'币种':>6}")
    print("-" * 60)

    for sym, pos in positions.items():
        name = names.get(sym, sym)
        curr = pos["currency"]
        rate = hkd_usd if curr == "USD" else 1.0
        unreal = 0.0
        if pos["shares"] > 0:
            price = prices.get(sym, 0)
            unreal = (price - pos["avg_cost"]) * pos["shares"]
        real = pos.get("realized_pnl", 0)

        total_unrealized += unreal * rate
        total_realized += real * rate

        print(f"{name:<16}  {unreal:>+12.0f}  {real:>+12.0f}  {curr:>6}")

    print("-" * 60)
    print(f"\n总计 (HKD 等值):")
    print(f"  未实现盈亏: {total_unrealized:>+12,.0f}")
    print(f"  已实现盈亏: {total_realized:>+12,.0f}")
    print(f"  合计:      {total_unrealized+total_realized:>+12,.0f}")


def cmd_history(args):
    data = load_portfolio()
    txns = data["transactions"]
    if args.symbol:
        txns = [t for t in txns if t["symbol"] == args.symbol]
    if not txns:
        print("无交易记录")
        return

    names = load_names()
    print(f"\n=== 交易历史 ({len(txns)} 笔) ===\n")
    print(f"{'日期':<12} {'动作':<6} {'标的':<16} {'股数':>6} {'价格':>10} {'币种':>5} {'策略':<20} {'备注':<30}")
    print("-" * 120)
    for t in txns:
        name = names.get(t["symbol"], t["symbol"])
        date = t["date"][:10]
        emoji = "🟢" if t["action"] == "buy" else "🔴"
        print(f"{date:<12} {emoji}{t['action']:<5} {name:<16} "
              f"{t['quantity']:>6} {t['price']:>10.2f} {t['currency']:>5} "
              f"{t.get('strategy',''):<20} {t.get('note',''):<30}")


def cmd_cash(args):
    data = load_portfolio()
    if args.action == "show":
        print(f"\n=== 现金余额 ===")
        for c, amt in data["cash"].items():
            print(f"  {c}: {amt:,.2f}")
    elif args.action == "set":
        data["cash"][args.currency] = args.amount
        save_portfolio(data)
        print(f"✅ 已设置 {args.currency} = {args.amount:,.2f}")
    elif args.action == "add":
        data["cash"][args.currency] = data["cash"].get(args.currency, 0) + args.amount
        save_portfolio(data)
        print(f"✅ {args.currency} +{args.amount:,.2f}, 当前 {data['cash'][args.currency]:,.2f}")


def cmd_position(args):
    data = load_portfolio()
    positions = calculate_positions(data)
    if args.symbol not in positions:
        print(f"无 {args.symbol} 记录")
        return
    pos = positions[args.symbol]
    names = load_names()
    name = names.get(args.symbol, args.symbol)

    print(f"\n=== {name} ({args.symbol}) 详情 ===\n")
    print(f"当前持仓: {pos['shares']} 股")
    if pos['shares'] > 0:
        print(f"平均成本: {pos['avg_cost']:.4f} {pos['currency']}")
        print(f"总成本: {pos['total_cost']:.2f} {pos['currency']}")
    print(f"首次建仓: {pos['first_date'][:10]}")
    print(f"最近交易: {pos['last_date'][:10]}")
    print(f"已实现盈亏: {pos.get('realized_pnl', 0):+.2f} {pos['currency']}")

    # 显示批次
    if pos.get("lots"):
        print(f"\n当前批次 (FIFO):")
        for lot in pos["lots"]:
            print(f"  {lot['date'][:10]}  {lot['qty']} 股 @ {lot['price']:.2f}")

    # 交易历史
    txns = [t for t in data["transactions"] if t["symbol"] == args.symbol]
    print(f"\n完整交易历史 ({len(txns)} 笔):")
    for t in txns:
        emoji = "🟢" if t["action"] == "buy" else "🔴"
        print(f"  {t['date'][:10]}  {emoji}{t['action']:<5} {t['quantity']:>4} 股 @ {t['price']:>8.2f}  "
              f"{t.get('strategy','-'):<20} {t.get('note','')}")


def cmd_export(args):
    """导出 CSV."""
    data = load_portfolio()
    out_path = DATA_DIR / f"portfolio_export_{datetime.now().strftime('%Y%m%d')}.csv"
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "symbol", "action", "quantity", "price",
                     "currency", "fees", "strategy", "note"])
        for t in data["transactions"]:
            w.writerow([t["date"][:10], t["symbol"], t["action"],
                         t["quantity"], t["price"], t["currency"],
                         t.get("fees", 0), t.get("strategy", ""), t.get("note", "")])
    print(f"✅ 已导出: {out_path}")


# ------------------------------------------------------------------ #
# CLI 入口
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(description="Portfolio 组合管理")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # buy
    p = sub.add_parser("buy", help="记录买入")
    p.add_argument("symbol")
    p.add_argument("quantity", type=int)
    p.add_argument("price", type=float)
    p.add_argument("--currency", choices=["HKD", "USD", "CNY", "KRW"])
    p.add_argument("--fees", type=float, default=0)
    p.add_argument("--note", default="")
    p.add_argument("--strategy", default="")
    p.add_argument("--date", help="ISO 日期, 默认 now")
    p.set_defaults(func=cmd_buy)

    # sell
    p = sub.add_parser("sell", help="记录卖出")
    p.add_argument("symbol")
    p.add_argument("quantity", type=int)
    p.add_argument("price", type=float)
    p.add_argument("--currency", choices=["HKD", "USD", "CNY", "KRW"])
    p.add_argument("--fees", type=float, default=0)
    p.add_argument("--note", default="")
    p.add_argument("--strategy", default="")
    p.add_argument("--date", help="ISO 日期, 默认 now")
    p.set_defaults(func=cmd_sell)

    # status
    p = sub.add_parser("status", help="当前持仓概览")
    p.add_argument("--detailed", action="store_true")
    p.set_defaults(func=cmd_status)

    # pnl
    p = sub.add_parser("pnl", help="盈亏分析")
    p.add_argument("--symbol", help="指定标的")
    p.set_defaults(func=cmd_pnl)

    # history
    p = sub.add_parser("history", help="交易历史")
    p.add_argument("--symbol", help="指定标的")
    p.set_defaults(func=cmd_history)

    # cash
    p = sub.add_parser("cash", help="现金管理")
    p.add_argument("action", choices=["show", "set", "add"])
    p.add_argument("currency", nargs="?", choices=["HKD", "USD", "CNY", "KRW"])
    p.add_argument("amount", type=float, nargs="?")
    p.set_defaults(func=cmd_cash)

    # position
    p = sub.add_parser("position", help="单只标的详情")
    p.add_argument("symbol")
    p.set_defaults(func=cmd_position)

    # export
    p = sub.add_parser("export", help="导出 CSV")
    p.set_defaults(func=cmd_export)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
