#!/usr/bin/env python3
"""Stock Tracker CLI — daily data pipeline for AI agent analysis."""

import argparse
import json
import sys
import os

# Ensure local modules resolve
sys.path.insert(0, os.path.dirname(__file__))


def cmd_fetch(args):
    from fetcher import fetch_all
    print("[Step 2] Fetching market data ...")
    results = fetch_all()
    for ticker, status in results.items():
        print(f"  {ticker:12s} {status}")
    print("[Done] fetch complete.\n")


def cmd_analyze(args):
    from analyzer import analyze_all
    print("[Step 3] Running technical analysis ...")
    results = analyze_all()
    print("\n" + "=" * 70)
    for ticker, r in results.items():
        if "error" in r:
            print(f"  {ticker:12s} ERROR: {r['error']}")
            continue
        sigs = ", ".join(r["signals"]) if r["signals"] else "无"
        print(
            f"  {ticker:12s} {r['name']:20s} "
            f"close={r['last_close']:>10.4f}  1d={r['pct_change_1d']:>+6.2f}%  "
            f"RSI={str(r['rsi14']):>6}  trend={r['trend']:4s}  signals=[{sigs}]"
        )
    print("=" * 70 + "\n")
    # Save JSON
    out = "tools/stock_tracker/data/analysis.json"
    with open(out, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"[Done] Analysis saved to {out}\n")


def cmd_backtest(args):
    from backtester import run_all, run_strategy, STRATEGY_MAP
    print("[Step 4] Running strategy backtests ...")

    if args.target == "all":
        results = run_all()
    elif args.target in STRATEGY_MAP:
        results = {args.target: run_strategy(args.target)}
    else:
        print(f"Unknown strategy: {args.target}")
        print(f"Available: {', '.join(STRATEGY_MAP)}")
        return

    print("\n" + "=" * 90)
    header = f"{'Strategy':30s} {'Return%':>8} {'AnnRet%':>8} {'MaxDD%':>8} {'Sharpe':>8} {'Trades':>7} {'Win%':>7}"
    print(header)
    print("-" * 90)
    for name, r in results.items():
        if "error" in r:
            print(f"  {name:28s} ERROR: {r['error']}")
            continue
        desc = r.get("description", name)
        print(
            f"  {desc:28s} "
            f"{r['total_return_pct']:>8.2f} "
            f"{r['ann_return_pct']:>8.2f} "
            f"{r['max_drawdown_pct']:>8.2f} "
            f"{r['sharpe']:>8.3f} "
            f"{r['num_trades']:>7} "
            f"{r['win_rate_pct']:>7.1f}"
        )
    print("=" * 90 + "\n")

    out = "tools/stock_tracker/data/backtest.json"
    with open(out, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"[Done] Backtest results saved to {out}\n")


def cmd_vision(args):
    from vision import vision_analyze
    ticker = args.ticker
    print(f"[Step 5] Vision analysis for {ticker} ...")
    result = vision_analyze(ticker)
    if "error" in result:
        print(f"  [SKIP] {result['error']}")
    else:
        print(f"\n--- GLM Vision: {ticker} ---")
        print(result.get("analysis", ""))
        print("---\n")


def main():
    parser = argparse.ArgumentParser(description="Stock Tracker CLI")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("fetch", help="Fetch latest market data")
    sub.add_parser("analyze", help="Run technical analysis")

    bt = sub.add_parser("backtest", help="Run backtests")
    bt_sub = bt.add_subparsers(dest="action")
    bt_run = bt_sub.add_parser("run", help="Run strategy/all")
    bt_run.add_argument("target", nargs="?", default="all",
                        help="Strategy name or 'all'")

    vis = sub.add_parser("vision", help="GLM-5V vision analysis")
    vis_sub = vis.add_subparsers(dest="vis_type")
    vis_stock = vis_sub.add_parser("stock", help="Analyze a stock chart")
    vis_stock.add_argument("ticker", help="Ticker symbol")

    args = parser.parse_args()

    if args.command == "fetch":
        cmd_fetch(args)
    elif args.command == "analyze":
        cmd_analyze(args)
    elif args.command == "backtest":
        if not hasattr(args, "action") or args.action != "run":
            parser.print_help()
        else:
            cmd_backtest(args)
    elif args.command == "vision":
        if not hasattr(args, "vis_type") or args.vis_type != "stock":
            parser.print_help()
        else:
            cmd_vision(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
