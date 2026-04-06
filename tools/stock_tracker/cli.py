#!/usr/bin/env python3
"""stock-tracker — 大模型概念股数据采集与分析 CLI。

用法:
    stock-tracker fetch              拉取最新行情（增量）
    stock-tracker fetch --init       初始化 3 个月历史数据
    stock-tracker fetch --range 1y   自定义拉取范围 (5d/1mo/3mo/6mo/1y)
    stock-tracker analyze            分析所有标的
    stock-tracker analyze NVDA       分析单只标的
    stock-tracker list               列出所有跟踪标的
    stock-tracker add SYMBOL NAME    添加标的 (如: stock-tracker add AAPL 苹果)
    stock-tracker remove SYMBOL      移除标的
    stock-tracker export             导出 CSV 路径
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# ------------------------------------------------------------------ #
# 路径和配置
# ------------------------------------------------------------------ #

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
CSV_PATH = DATA_DIR / "daily.csv"
WATCHLIST_PATH = DATA_DIR / "watchlist.json"

CSV_FIELDS = [
    "date", "symbol", "name", "open", "high", "low", "close",
    "volume", "prev_close", "change_pct",
]

DEFAULT_WATCHLIST = {
    "2513.HK": "智谱",
    "0100.HK": "MiniMax",
    "0700.HK": "腾讯",
    "9988.HK": "阿里巴巴",
    "NVDA": "英伟达",
    "MSFT": "微软",
    "GOOGL": "谷歌",
}


# ------------------------------------------------------------------ #
# Watchlist 管理
# ------------------------------------------------------------------ #

def load_watchlist() -> dict[str, str]:
    if WATCHLIST_PATH.exists():
        with open(WATCHLIST_PATH, encoding="utf-8") as f:
            return json.load(f)
    # 首次使用，写入默认列表
    save_watchlist(DEFAULT_WATCHLIST)
    return dict(DEFAULT_WATCHLIST)


def save_watchlist(wl: dict[str, str]):
    with open(WATCHLIST_PATH, "w", encoding="utf-8") as f:
        json.dump(wl, f, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ #
# 数据采集
# ------------------------------------------------------------------ #

def _round(v, n=2):
    return round(v, n) if v is not None else None


# 港股代码 → 东方财富 secid 映射（市场代码 116 = 港股）
def _to_eastmoney_secid(symbol: str) -> str | None:
    """将 Yahoo 格式的港股代码转为东方财富 secid，美股返回 None。"""
    if not symbol.endswith(".HK"):
        return None
    code = symbol.replace(".HK", "").zfill(5)
    return f"116.{code}"


def _range_to_days(range_: str) -> int:
    """将 Yahoo 风格的 range 转为天数。"""
    mapping = {"5d": 5, "1mo": 30, "3mo": 90, "6mo": 180, "1y": 365}
    return mapping.get(range_, 30)


def _fetch_yahoo(symbol: str, name: str, range_: str) -> list[dict]:
    """从 Yahoo Finance 拉取数据。"""
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        f"?interval=1d&range={range_}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
    except Exception:
        return []

    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    ts = result.get("timestamp", [])

    if not ts:
        return []

    rows = []
    for i in range(len(ts)):
        c = quote["close"][i]
        if c is None:
            continue
        prev = quote["close"][i - 1] if i > 0 and quote["close"][i - 1] else None
        rows.append({
            "date": datetime.fromtimestamp(ts[i]).strftime("%Y-%m-%d"),
            "symbol": symbol,
            "name": name,
            "open": _round(quote["open"][i]),
            "high": _round(quote["high"][i]),
            "low": _round(quote["low"][i]),
            "close": _round(c),
            "volume": quote["volume"][i] or 0,
            "prev_close": _round(prev),
            "change_pct": _round((c - prev) / prev * 100) if prev else None,
        })
    return rows


def _fetch_eastmoney(symbol: str, name: str, range_: str) -> list[dict]:
    """从东方财富拉取港股数据（备用数据源）。"""
    secid = _to_eastmoney_secid(symbol)
    if secid is None:
        return []

    days = _range_to_days(range_)
    end = datetime.now()
    start = datetime(end.year, end.month, end.day)
    # 往前推 days 天
    import calendar
    from datetime import timedelta
    start = end - timedelta(days=days + 10)  # 多取几天容错
    beg = start.strftime("%Y%m%d")
    end_s = end.strftime("%Y%m%d")

    url = (
        f"https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}"
        f"&fields1=f1,f2,f3,f4,f5,f6"
        f"&fields2=f51,f52,f53,f54,f55,f56,f57"
        f"&klt=101&fqt=0&beg={beg}&end={end_s}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
    except Exception:
        return []

    klines = (data.get("data") or {}).get("klines") or []
    if not klines:
        return []

    pre_k_price = (data.get("data") or {}).get("preKPrice", 0)

    rows = []
    prev_close = pre_k_price or None
    for line in klines:
        # 格式: date,open,close,high,low,volume,amount
        parts = line.split(",")
        if len(parts) < 7:
            continue
        date, open_, close, high, low, vol, amount = parts
        close_f = float(close)
        chg = _round((close_f - prev_close) / prev_close * 100) if prev_close else None
        rows.append({
            "date": date,
            "symbol": symbol,
            "name": name,
            "open": float(open_),
            "high": float(high),
            "low": float(low),
            "close": close_f,
            "volume": int(float(vol)),
            "prev_close": _round(prev_close),
            "change_pct": chg,
        })
        prev_close = close_f
    return rows


def fetch_history(symbol: str, name: str, range_: str = "5d") -> list[dict]:
    """拉取历史数据，Yahoo Finance 优先，港股数据不足时自动回退到东方财富。"""
    rows = _fetch_yahoo(symbol, name, range_)

    # 如果是港股且 Yahoo 数据不足（少于预期天数的一半），用东方财富补充
    if symbol.endswith(".HK"):
        expected = max(_range_to_days(range_) * 0.5, 3)
        if len(rows) < expected:
            em_rows = _fetch_eastmoney(symbol, name, range_)
            if len(em_rows) > len(rows):
                src = "东方财富"
                rows = em_rows
            else:
                src = "Yahoo"
            if rows:
                print(f"    [{src}提供 {len(rows)} 条]", end="")
        else:
            if rows:
                print(f"    [Yahoo提供 {len(rows)} 条]", end="")
    return rows


def load_existing_keys() -> set[str]:
    keys = set()
    if CSV_PATH.exists():
        with open(CSV_PATH, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                keys.add(f"{row['date']}|{row['symbol']}")
    return keys


# ------------------------------------------------------------------ #
# 分析引擎
# ------------------------------------------------------------------ #

def load_csv_data() -> dict[str, list[dict]]:
    if not CSV_PATH.exists():
        print("暂无数据，请先运行: stock-tracker fetch --init")
        sys.exit(1)

    groups = defaultdict(list)
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            row["close"] = float(row["close"]) if row["close"] else None
            row["high"] = float(row["high"]) if row["high"] else None
            row["low"] = float(row["low"]) if row["low"] else None
            row["volume"] = int(row["volume"]) if row["volume"] else 0
            row["change_pct"] = float(row["change_pct"]) if row["change_pct"] else None
            groups[row["symbol"]].append(row)

    for sym in groups:
        seen = {}
        for row in groups[sym]:
            seen[row["date"]] = row
        groups[sym] = sorted(seen.values(), key=lambda r: r["date"])
    return dict(groups)


def calc_ma(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains.append(diff)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(diff))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    return round(100 - (100 / (1 + avg_gain / avg_loss)), 1)


def calc_volatility(closes: list[float], period: int = 20) -> float | None:
    if len(closes) < period + 1:
        return None
    returns = []
    for i in range(-period, 0):
        if closes[i - 1] != 0:
            returns.append((closes[i] - closes[i - 1]) / closes[i - 1])
    if not returns:
        return None
    avg = sum(returns) / len(returns)
    var = sum((r - avg) ** 2 for r in returns) / len(returns)
    return round((var ** 0.5) * (252 ** 0.5) * 100, 1)


def print_analysis(symbol: str, rows: list[dict]):
    name = rows[-1]["name"]
    closes = [r["close"] for r in rows if r["close"] is not None]

    if len(closes) < 2:
        print(f"\n{'='*50}")
        print(f"{name} ({symbol}) — 数据不足（仅 {len(closes)} 天）")
        return

    cur = closes[-1]
    ma5 = calc_ma(closes, 5)
    ma10 = calc_ma(closes, 10)
    ma20 = calc_ma(closes, 20)
    rsi_val = calc_rsi(closes)
    vol = calc_volatility(closes)

    chg_1d = rows[-1]["change_pct"]
    chg_5d = ((cur - closes[-6]) / closes[-6] * 100) if len(closes) >= 6 else None
    chg_20d = ((cur - closes[-21]) / closes[-21] * 100) if len(closes) >= 21 else None

    high_20 = max(closes[-20:]) if len(closes) >= 20 else max(closes)
    low_20 = min(closes[-20:]) if len(closes) >= 20 else min(closes)

    print(f"\n{'='*50}")
    print(f"{name} ({symbol})")
    print(f"{'='*50}")
    print(f"  现价:     {cur:.2f}")
    print(f"  今日涨跌: {chg_1d:+.2f}%" if chg_1d else "  今日涨跌: --")
    if chg_5d is not None:
        print(f"  5日涨跌:  {chg_5d:+.2f}%")
    if chg_20d is not None:
        print(f"  20日涨跌: {chg_20d:+.2f}%")

    print(f"\n  均线:")
    for label, val in [("MA5", ma5), ("MA10", ma10), ("MA20", ma20)]:
        if val:
            pos = "上方" if cur > val else "下方"
            print(f"    {label:5s} {val:.2f}  (股价在{pos}, 偏离 {(cur/val-1)*100:+.1f}%)")

    if rsi_val is not None:
        tag = "超买" if rsi_val > 70 else ("超卖" if rsi_val < 30 else "中性")
        print(f"\n  RSI(14): {rsi_val}  ({tag})")

    if vol is not None:
        risk = "高" if vol > 80 else ("中" if vol > 40 else "低")
        print(f"  年化波动率: {vol}%  (风险: {risk})")

    print(f"\n  近20日区间: {low_20:.2f} — {high_20:.2f}")
    if high_20 != low_20:
        pos = (cur - low_20) / (high_20 - low_20) * 100
        print(f"  当前位置:   {pos:.0f}% (0%=最低, 100%=最高)")

    print(f"\n  综合信号: ", end="")
    signals = []
    if ma5 and ma20:
        signals.append("多头" if ma5 > ma20 else "空头")
    if rsi_val and rsi_val > 70:
        signals.append("RSI超买，注意回调")
    elif rsi_val and rsi_val < 30:
        signals.append("RSI超卖，可能反弹")
    if vol and vol > 80:
        signals.append("波动率极高，控制仓位")
    print(" | ".join(signals) if signals else "数据不足")


# ------------------------------------------------------------------ #
# CLI 子命令
# ------------------------------------------------------------------ #

def cmd_fetch(args):
    wl = load_watchlist()
    if args.init:
        range_ = "3mo"
    elif args.range:
        range_ = args.range
    else:
        range_ = "5d"

    existing = load_existing_keys()
    file_exists = CSV_PATH.exists()

    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            writer.writeheader()

        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        print(f"[{now}] 采集 {len(wl)} 只标的 (range={range_})...")

        total_new = 0
        for symbol, name in wl.items():
            rows = fetch_history(symbol, name, range_)
            new = 0
            for row in rows:
                key = f"{row['date']}|{row['symbol']}"
                if key not in existing:
                    writer.writerow(row)
                    existing.add(key)
                    new += 1
            if rows:
                latest = rows[-1]
                chg = f"{latest['change_pct']:+.2f}%" if latest["change_pct"] else "--"
                print(f"  ✓ {name} ({symbol}): {latest['close']} ({chg}) [+{new}条]")
            else:
                print(f"  ✗ {symbol}: 无数据")
            total_new += new

    print(f"\n新增 {total_new} 条，数据文件: {CSV_PATH}")


def cmd_analyze(args):
    data = load_csv_data()
    total = sum(len(v) for v in data.values())
    print(f"已加载 {len(data)} 只标的, 共 {total} 条记录\n")

    if args.symbol:
        # 分析指定标的（支持模糊匹配）
        target = args.symbol.upper()
        found = False
        for sym, rows in data.items():
            if target in sym.upper() or target in rows[-1]["name"]:
                print_analysis(sym, rows)
                found = True
        if not found:
            print(f"未找到 '{args.symbol}'，已跟踪标的:")
            for sym, rows in sorted(data.items()):
                print(f"  {sym}: {rows[-1]['name']}")
    else:
        for sym, rows in sorted(data.items()):
            print_analysis(sym, rows)

    print(f"\n{'='*50}")
    print("提示: 每个交易日运行 stock-tracker fetch 更新数据")


def cmd_list(args):
    wl = load_watchlist()
    print(f"跟踪列表 ({len(wl)} 只):\n")
    print(f"  {'代码':<12} {'名称'}")
    print(f"  {'─'*12} {'─'*10}")
    for symbol, name in wl.items():
        print(f"  {symbol:<12} {name}")
    print(f"\n配置文件: {WATCHLIST_PATH}")


def cmd_add(args):
    wl = load_watchlist()
    symbol = args.symbol.upper()
    if symbol in wl:
        print(f"'{symbol}' 已在列表中 (名称: {wl[symbol]})")
        return
    # 验证代码是否有效
    print(f"验证 {symbol}...", end=" ", flush=True)
    rows = fetch_history(symbol, args.name, "5d")
    if rows:
        wl[symbol] = args.name
        save_watchlist(wl)
        print(f"✓ 已添加 {args.name} ({symbol})，最新价: {rows[-1]['close']}")
    else:
        print(f"✗ 无法获取 {symbol} 的数据，请检查代码是否正确")


def cmd_remove(args):
    wl = load_watchlist()
    symbol = args.symbol.upper()
    if symbol not in wl:
        print(f"'{symbol}' 不在列表中")
        return
    name = wl.pop(symbol)
    save_watchlist(wl)
    print(f"已移除 {name} ({symbol})")


def cmd_export(args):
    if CSV_PATH.exists():
        import os
        size = os.path.getsize(CSV_PATH)
        lines = sum(1 for _ in open(CSV_PATH)) - 1
        print(f"数据文件: {CSV_PATH}")
        print(f"记录数:   {lines}")
        print(f"文件大小: {size / 1024:.1f} KB")
    else:
        print("暂无数据，请先运行: stock-tracker fetch --init")


def cmd_backtest(args):
    from pathlib import Path as _P; import sys as _s; _s.path.insert(0, str(_P(__file__).parent)); import backtest
    if args.action == "list":
        backtest.cmd_list()
    elif args.action == "run":
        if not args.strategy:
            print("请指定策略: stock-tracker backtest run <策略ID|all>")
            return
        params = {}
        if args.param:
            for kv in args.param:
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        params[k] = float(v)
                    except ValueError:
                        if "," in v:
                            params[k] = v.split(",")
                        else:
                            params[k] = v
        backtest.cmd_run(args.strategy, params if params else None)
    else:
        print("用法:")
        print("  stock-tracker backtest list                    列出所有策略")
        print("  stock-tracker backtest run <策略ID|all>        运行回测")
        print("  stock-tracker backtest run <策略> --param k=v  自定义参数")


def cmd_vision_key(args):
    from pathlib import Path as _P; import sys as _s; _s.path.insert(0, str(_P(__file__).parent)); import vision
    vision.save_api_key(args.key)
    print(f"✓ GLM-5V-Turbo API Key 已保存（权限 600）")


def cmd_vision(args):
    from pathlib import Path as _P; import sys as _s; _s.path.insert(0, str(_P(__file__).parent)); import vision
    if not vision._load_api_key():
        print("未配置 API Key，请先运行: stock-tracker vision-key YOUR_KEY")
        return
    if args.action == "screenshot":
        if not args.target:
            print("请指定截图文件路径: stock-tracker vision screenshot /path/to/image.png")
            return
        print("分析截图中...", flush=True)
        result = vision.analyze_screenshot(args.target)
        print(result)
    elif args.action == "chart":
        if not args.target:
            print("请指定 K 线图路径: stock-tracker vision chart /path/to/chart.png")
            return
        print("分析走势图中...", flush=True)
        result = vision.analyze_chart(args.target)
        print(result)
    elif args.action == "stock":
        if not args.target:
            print("请指定股票代码: stock-tracker vision stock 2513.HK")
            return
        print(f"自动截取 {args.target} 行情页面（东方财富）...", flush=True)
        result = vision.analyze_stock_page(args.target)
        print(result)
    elif args.action == "stockchart":
        if not args.target:
            print("请指定股票代码: stock-tracker vision stockchart 0100.HK")
            return
        print(f"自动截取 {args.target} 走势图（东方财富）...", flush=True)
        result = vision.analyze_stock_chart(args.target)
        print(result)
    elif args.action == "url":
        if not args.target:
            print("请指定网页 URL: stock-tracker vision url https://...")
            return
        print(f"截取并分析 {args.target}...", flush=True)
        result = vision.analyze_url_page(args.target)
        print(result)
    elif args.action == "compare":
        paths = [args.target] + (args.extra or [])
        if len(paths) < 2:
            print("对比需要至少 2 张截图: stock-tracker vision compare img1.png img2.png")
            return
        print(f"对比 {len(paths)} 张截图...", flush=True)
        result = vision.compare_stocks(paths)
        print(result)
    elif args.action == "earnings":
        if not args.target:
            print("请指定视频 URL: stock-tracker vision earnings https://...")
            return
        print(f"分析财报发布会视频...", flush=True)
        result = vision.analyze_earnings_call(args.target)
        print(result)
    elif args.action == "launch":
        if not args.target:
            print("请指定视频 URL: stock-tracker vision launch https://...")
            return
        print(f"分析产品发布会视频...", flush=True)
        result = vision.analyze_product_launch(args.target)
        print(result)
    elif args.action == "kol":
        if not args.target:
            print("请指定视频 URL: stock-tracker vision kol https://...")
            return
        print(f"分析财经博主视频...", flush=True)
        result = vision.analyze_kol_opinion(args.target)
        print(result)
    elif args.action == "video":
        if not args.target:
            print("请指定视频 URL: stock-tracker vision video https://...")
            return
        prompt = " ".join(args.extra) if args.extra else None
        print(f"分析视频中...", flush=True)
        result = vision.analyze_video_general(args.target, prompt)
        print(result)
    else:
        print("用法:")
        print("  按股票代码自动分析（推荐，自动截取东方财富）:")
        print("    stock-tracker vision stock <代码>          行情数据分析 (如 2513.HK)")
        print("    stock-tracker vision stockchart <代码>     走势图技术分析 (如 0100.HK)")
        print("")
        print("  图片分析:")
        print("    stock-tracker vision screenshot <图片>     分析财务/行情截图")
        print("    stock-tracker vision chart <图片>          分析 K 线走势图")
        print("    stock-tracker vision url <URL>             截取网页并分析")
        print("    stock-tracker vision compare <图1> <图2>   对比多张截图")
        print("")
        print("  视频分析:")
        print("    stock-tracker vision earnings <视频URL>    财报发布会/业绩说明会")
        print("    stock-tracker vision launch <视频URL>      产品发布会")
        print("    stock-tracker vision kol <视频URL>         财经博主分析视频")
        print("    stock-tracker vision video <视频URL> [提示词]  通用视频分析")


# ------------------------------------------------------------------ #
# 入口
# ------------------------------------------------------------------ #

def main():
    parser = argparse.ArgumentParser(
        prog="stock-tracker",
        description="大模型概念股数据采集与分析工具",
    )
    sub = parser.add_subparsers(dest="command")

    # fetch
    p_fetch = sub.add_parser("fetch", help="拉取行情数据")
    p_fetch.add_argument("--init", action="store_true", help="初始化拉取 3 个月历史")
    p_fetch.add_argument("--range", type=str, help="自定义范围: 5d/1mo/3mo/6mo/1y")

    # analyze
    p_analyze = sub.add_parser("analyze", help="技术分析报告")
    p_analyze.add_argument("symbol", nargs="?", help="指定标的代码 (可选)")

    # list
    sub.add_parser("list", help="查看跟踪列表")

    # add
    p_add = sub.add_parser("add", help="添加标的")
    p_add.add_argument("symbol", help="股票代码 (如 AAPL, 0700.HK)")
    p_add.add_argument("name", help="中文名称")

    # remove
    p_rm = sub.add_parser("remove", help="移除标的")
    p_rm.add_argument("symbol", help="股票代码")

    # export
    sub.add_parser("export", help="查看数据文件信息")

    # backtest
    p_bt = sub.add_parser("backtest", help="策略回测")
    p_bt.add_argument("action", nargs="?", default="help",
                      choices=["list", "run", "help"], help="操作类型")
    p_bt.add_argument("strategy", nargs="?", help="策略ID (如 oil_airline) 或 all")
    p_bt.add_argument("--param", action="append", help="参数 key=value (可多次)")

    # vision-key
    p_vk = sub.add_parser("vision-key", help="配置 GLM-5V-Turbo API Key")
    p_vk.add_argument("key", help="API Key")

    # vision
    p_v = sub.add_parser("vision", help="AI 视觉分析 (GLM-5V-Turbo)")
    p_v.add_argument("action", nargs="?", default="help",
                     choices=["screenshot", "chart", "stock", "stockchart",
                              "url", "compare",
                              "earnings", "launch", "kol", "video", "help"],
                     help="分析类型")
    p_v.add_argument("target", nargs="?", help="图片路径或 URL")
    p_v.add_argument("extra", nargs="*", help="额外图片（compare 模式）")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    cmds = {
        "fetch": cmd_fetch,
        "analyze": cmd_analyze,
        "list": cmd_list,
        "add": cmd_add,
        "remove": cmd_remove,
        "export": cmd_export,
        "backtest": cmd_backtest,
        "vision-key": cmd_vision_key,
        "vision": cmd_vision,
    }
    cmds[args.command](args)


if __name__ == "__main__":
    main()
