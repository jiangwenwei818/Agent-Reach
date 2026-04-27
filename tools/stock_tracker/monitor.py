#!/usr/bin/env python3
"""盘中价格监控 — 轻量级，只查价格+告警，不跑回测。

用法:
    python3 monitor.py                  检查所有标的
    python3 monitor.py --symbol 2513.HK 只检查指定标的
    python3 monitor.py --open           开盘速报模式（简洁）
    python3 monitor.py --close          收盘确认模式
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import alert

# ------------------------------------------------------------------ #
# 价格告警规则
# ------------------------------------------------------------------ #

# 格式: symbol -> [(条件名, 方向, 价格, 告警内容)]
# 方向: "below" = 跌破, "above" = 突破
ALERT_RULES_PATH = Path(__file__).parent / "data" / "alert_rules.json"

DEFAULT_RULES = {
    "2513.HK": [
        {"name": "止损", "direction": "below", "price": 835, "msg": "智谱跌破835止损线！立刻止损"},
        {"name": "止盈", "direction": "above", "price": 925, "msg": "智谱突破925双顶阻力！考虑止盈"},
        {"name": "移动止盈+5%", "direction": "below", "price": 0, "msg": "智谱触发移动止损", "dynamic": True},
        {"name": "暴跌", "direction": "change_below", "price": -8, "msg": "智谱单日暴跌超8%"},
        {"name": "暴涨", "direction": "change_above", "price": 10, "msg": "智谱单日暴涨超10%"},
    ],
    "0100.HK": [
        {"name": "关键支撑", "direction": "below", "price": 950, "msg": "MiniMax跌破950支撑"},
        {"name": "暴跌", "direction": "change_below", "price": -8, "msg": "MiniMax单日暴跌超8%"},
        {"name": "暴涨", "direction": "change_above", "price": 10, "msg": "MiniMax单日暴涨超10%"},
    ],
    "CL=F": [
        {"name": "油价反弹", "direction": "above", "price": 105, "msg": "WTI反弹到$105，关注做空机会"},
        {"name": "油价崩盘", "direction": "below", "price": 80, "msg": "WTI跌破$80，停火预期充分消化"},
    ],
    "GC=F": [
        {"name": "黄金新高", "direction": "above", "price": 5000, "msg": "黄金突破$5000！"},
        {"name": "黄金回调", "direction": "below", "price": 4500, "msg": "黄金跌破$4500支撑"},
    ],
}


def load_rules() -> dict:
    if ALERT_RULES_PATH.exists():
        with open(ALERT_RULES_PATH, encoding="utf-8") as f:
            return json.load(f)
    # 首次使用写入默认规则
    save_rules(DEFAULT_RULES)
    return DEFAULT_RULES


def save_rules(rules: dict):
    with open(ALERT_RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ #
# 价格获取
# ------------------------------------------------------------------ #

NAMES = {}


def _is_kr_code(sym: str) -> bool:
    """韩股代码判定: 纯 6 位数字 (000660, 035420 等)。"""
    return len(sym) == 6 and sym.isdigit()


def _fetch_kr_realtime(codes: list[str]) -> dict[str, dict]:
    """韩股实时价格 — 走 Naver (delayTime=0), 不走 Yahoo 15 分钟延迟。"""
    results = {}
    kr_wl_path = Path(__file__).parent / "data" / "kr_watchlist.json"
    kr_names = {}
    if kr_wl_path.exists():
        with open(kr_wl_path, encoding="utf-8") as f:
            kr_names = json.load(f)

    for code in codes:
        url = f"https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                d = json.loads(resp.read())["datas"][0]
            price = int(d["closePriceRaw"])
            change = int(d["compareToPreviousClosePriceRaw"])
            prev = price - change
            results[code] = {
                "price": price,
                "prev": prev,
                "high": int(d["highPriceRaw"]),
                "low": int(d["lowPriceRaw"]),
                "change_pct": float(d["fluctuationsRatioRaw"]),
                "name": kr_names.get(code, d.get("stockName", code)),
            }
        except Exception as e:
            print(f"  [!] {code} Naver 获取失败: {e}")
    return results


def fetch_realtime(symbols: list[str]) -> dict[str, dict]:
    """批量获取实时价格。韩股走 Naver, 港美股走 Yahoo。"""
    results = {}

    # 分离韩股 vs 港美股
    kr_codes = [s for s in symbols if _is_kr_code(s)]
    other_syms = [s for s in symbols if not _is_kr_code(s)]

    # 韩股: Naver 实时
    if kr_codes:
        results.update(_fetch_kr_realtime(kr_codes))

    # 港美股: 腾讯优先 + Yahoo 兜底 (via datasource.py)
    if other_syms:
        wl_path = Path(__file__).parent / "data" / "watchlist.json"
        if wl_path.exists():
            with open(wl_path, encoding="utf-8") as f:
                NAMES.update(json.load(f))

        try:
            from datasource import quotes as ds_quotes
            ds_results = ds_quotes(other_syms)
            for sym, r in ds_results.items():
                results[sym] = {
                    "price": r["price"],
                    "prev": r["prev_close"],
                    "high": r["high"],
                    "low": r["low"],
                    "change_pct": r["change_pct"],
                    "name": r.get("name") or NAMES.get(sym, sym),
                }
        except ImportError:
            # datasource.py 不可用时走 Yahoo 老路径
            syms_str = ",".join(other_syms)
            url = f"https://query1.finance.yahoo.com/v7/finance/spark?symbols={syms_str}&range=1d&interval=5m"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})

            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read())
            except Exception as e:
                print(f"[监控] Yahoo 获取数据失败: {e}")
                return results

            for item in data.get("spark", {}).get("result", []):
                sym = item["symbol"]
                meta = item["response"][0]["meta"]
                price = meta.get("regularMarketPrice", 0)
                prev = meta.get("previousClose", 0)
                high = meta.get("regularMarketDayHigh", 0)
                low = meta.get("regularMarketDayLow", 0)

                if price and prev:
                    results[sym] = {
                    "price": price,
                    "prev": prev,
                    "high": high,
                    "low": low,
                    "change_pct": (price - prev) / prev * 100,
                    "name": NAMES.get(sym, sym),
                }
    return results


# ------------------------------------------------------------------ #
# 告警检查
# ------------------------------------------------------------------ #

ALERT_STATE_PATH = Path(__file__).parent / "data" / "alert_state.json"
PORTFOLIO_PATH = Path(__file__).parent / "data" / "portfolio.json"


def _load_alert_state() -> dict:
    if ALERT_STATE_PATH.exists():
        with ALERT_STATE_PATH.open(encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_alert_state(state: dict):
    with ALERT_STATE_PATH.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _get_portfolio_symbols() -> set[str]:
    """读取当前持仓标的列表."""
    if not PORTFOLIO_PATH.exists():
        return set()
    try:
        with PORTFOLIO_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
        syms = set()
        for txn in data.get("transactions", []):
            syms.add(txn["symbol"])
        return syms
    except Exception:
        return set()


def check_alerts(prices: dict[str, dict], rules: dict) -> list[str]:
    """检查价格是否触发告警规则.

    改进:
    1. 已触发的 below/above 规则不重复告警 (状态跟踪)
    2. change_below/change_above 每天可重复 (日内波动)
    3. 持仓标的 = 🔴高优先, 非持仓 = ⚪低优先
    """
    alerts = []
    state = _load_alert_state()
    portfolio_syms = _get_portfolio_symbols()
    today = datetime.now().strftime("%Y-%m-%d")

    for sym, rule_list in rules.items():
        if sym not in prices:
            continue

        p = prices[sym]
        price = p["price"]
        chg = p["change_pct"]
        name = p["name"]
        is_held = sym in portfolio_syms

        for rule in rule_list:
            triggered = False
            direction = rule.get("direction", "")
            rule_key = f"{sym}:{rule['name']}"

            if direction == "below" and price <= rule["price"] and rule["price"] > 0:
                triggered = True
            elif direction == "above" and price >= rule["price"] and rule["price"] > 0:
                triggered = True
            elif direction == "change_below" and chg <= rule["price"]:
                triggered = True
            elif direction == "change_above" and chg >= rule["price"]:
                triggered = True

            if not triggered:
                # 价格脱离触发区 → 重置状态 (下次再进入可再触发)
                if rule_key in state and direction in ("below", "above"):
                    del state[rule_key]
                continue

            # below/above: 已触发过则沉默
            if direction in ("below", "above"):
                if rule_key in state:
                    continue  # 已触发, 跳过
                state[rule_key] = today

            # change_below/change_above: 每天只触发 1 次
            if direction in ("change_below", "change_above"):
                day_key = f"{rule_key}:{today}"
                if day_key in state:
                    continue
                state[day_key] = today

            # 构造告警消息
            priority = "🔴" if is_held else "⚪"
            msg = f"{priority} {name}({sym}) ${price:.2f} ({chg:+.2f}%) — {rule['msg']}"
            alerts.append(msg)

    _save_alert_state(state)

    # 持仓告警排前面
    alerts.sort(key=lambda x: (0 if x.startswith("🔴") else 1))
    return alerts


# ------------------------------------------------------------------ #
# 输出模式
# ------------------------------------------------------------------ #

def print_open_report(prices: dict[str, dict]):
    """开盘速报 — 简洁。"""
    now = datetime.now().strftime("%H:%M")
    print(f"📊 开盘速报 ({now})\n")

    # 按涨跌排序
    items = sorted(prices.items(), key=lambda x: x[1]["change_pct"], reverse=True)
    for sym, p in items:
        arrow = "📈" if p["change_pct"] > 0 else "📉"
        print(f"  {arrow} {p['name']:8} {p['price']:>10.2f} ({p['change_pct']:>+6.2f}%)")


def print_close_report(prices: dict[str, dict]):
    """收盘确认 — 包含高低区间。"""
    now = datetime.now().strftime("%H:%M")
    print(f"📊 收盘确认 ({now})\n")
    print(f"  {'标的':<10} {'收盘':>8} {'涨跌%':>7} {'盘中高':>8} {'盘中低':>8} {'区间位置':>6}")
    print(f"  {'─'*10} {'─'*8} {'─'*7} {'─'*8} {'─'*8} {'─'*6}")

    for sym, p in sorted(prices.items(), key=lambda x: x[1]["change_pct"], reverse=True):
        pos = (p["price"] - p["low"]) / (p["high"] - p["low"]) * 100 if p["high"] != p["low"] else 50
        print(f"  {p['name']:<10} {p['price']:>8.2f} {p['change_pct']:>+6.2f}% {p['high']:>8.2f} {p['low']:>8.2f} {pos:>5.0f}%")


def print_monitor(prices: dict[str, dict]):
    """盘中监控 — 标准模式。"""
    now = datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] 盘中监控\n")

    for sym, p in sorted(prices.items(), key=lambda x: x[1]["change_pct"], reverse=True):
        arrow = "↑" if p["change_pct"] > 0 else "↓"
        print(f"  {p['name']:8} {p['price']:>10.2f} {arrow}{abs(p['change_pct']):>5.2f}%  "
              f"(高:{p['high']:.2f} 低:{p['low']:.2f})")


# ------------------------------------------------------------------ #
# 主入口
# ------------------------------------------------------------------ #

_fired_alerts: set[str] = set()  # 防重复: 同一规则同一天只推一次
_fired_reset_date: str = ""


def _fire_alerts(alerts: list[str], rules_triggered: list[tuple[str, str]]):
    """发送告警，同一条规则同一天只推一次。"""
    global _fired_alerts, _fired_reset_date

    today = datetime.now().strftime("%Y-%m-%d")
    if _fired_reset_date != today:
        _fired_alerts.clear()
        _fired_reset_date = today

    new_alerts = []
    for msg, (sym, rule_name) in zip(alerts, rules_triggered):
        key = f"{today}|{sym}|{rule_name}"
        if key not in _fired_alerts:
            _fired_alerts.add(key)
            new_alerts.append(msg)

    if new_alerts:
        print(f"\n{'='*50}")
        print(f"  触发 {len(new_alerts)} 个新告警!")
        print(f"{'='*50}")
        for a in new_alerts:
            print(f"  {a}")

        title = f"🚨 盘中告警 ({len(new_alerts)}个)"
        content = "\n".join(new_alerts)
        alert.send_alert(title, content)


def check_alerts_with_names(prices: dict[str, dict], rules: dict) -> tuple[list[str], list[tuple[str, str]]]:
    """check_alerts 的增强版，同时返回 (sym, rule_name) 元组列表用于防重复。"""
    alerts = []
    triggered_keys = []

    for sym, rule_list in rules.items():
        if sym not in prices:
            continue
        p = prices[sym]
        price = p["price"]
        chg = p["change_pct"]
        name = p["name"]

        for rule in rule_list:
            triggered = False
            direction = rule.get("direction", "")

            if direction == "below" and price <= rule["price"] and rule["price"] > 0:
                triggered = True
            elif direction == "above" and price >= rule["price"] and rule["price"] > 0:
                triggered = True
            elif direction == "change_below" and chg <= rule["price"]:
                triggered = True
            elif direction == "change_above" and chg >= rule["price"]:
                triggered = True

            if triggered:
                msg = f"🚨 {name}({sym}) {'₩' if _is_kr_code(sym) else '$'}{price:,.0f} ({chg:+.2f}%) — {rule['msg']}"
                alerts.append(msg)
                triggered_keys.append((sym, rule["name"]))

    return alerts, triggered_keys


def _load_all_symbols(market: str) -> list[str]:
    """按 market 过滤加载所有 watchlist 标的。"""
    symbols = []
    wl_path = Path(__file__).parent / "data" / "watchlist.json"
    kr_wl_path = Path(__file__).parent / "data" / "kr_watchlist.json"

    if market in ("hk", "us", "all"):
        if wl_path.exists():
            with open(wl_path, encoding="utf-8") as f:
                wl = json.load(f)
            if market == "hk":
                symbols += [s for s in wl if s.endswith(".HK")]
            elif market == "us":
                symbols += [s for s in wl if not s.endswith(".HK")]
            else:
                symbols += list(wl.keys())

    if market in ("kr", "all"):
        if kr_wl_path.exists():
            with open(kr_wl_path, encoding="utf-8") as f:
                symbols += list(json.load(f).keys())

    return symbols


def run_once(symbols: list[str], mode: str = "monitor"):
    """单次检查 + 告警。使用持久化状态的 check_alerts (沉默+持仓过滤)。"""
    prices = fetch_realtime(symbols)
    if not prices:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] 获取价格失败")
        return

    if mode == "open":
        print_open_report(prices)
    elif mode == "close":
        print_close_report(prices)
    else:
        print_monitor(prices)

    rules = load_rules()
    alerts = check_alerts(prices, rules)  # 新版: 持久化沉默 + 持仓过滤
    if alerts:
        print(f"\n{'='*50}")
        print(f"  触发 {len(alerts)} 个告警!")
        print(f"{'='*50}")
        for a in alerts:
            print(f"  {a}")
        title = f"🚨 盘中告警 ({len(alerts)}个)"
        content = "\n".join(alerts)
        alert.send_alert(title, content)


def main():
    import signal
    import time

    parser = argparse.ArgumentParser(description="盘中价格监控")
    parser.add_argument("--symbol", nargs="*", help="只监控指定标的")
    parser.add_argument("--open", action="store_true", help="开盘速报模式")
    parser.add_argument("--close", action="store_true", help="收盘确认模式")
    parser.add_argument("--market", choices=["hk", "us", "kr", "all"], default="all",
                        help="市场过滤 (新增 kr)")
    parser.add_argument("--loop", type=int, metavar="SEC", default=0,
                        help="循环监控间隔秒 (如 300=每5分钟)")
    args = parser.parse_args()

    mode = "open" if getattr(args, "open") else ("close" if args.close else "monitor")

    # 确定标的
    if args.symbol:
        symbols = args.symbol
    else:
        symbols = _load_all_symbols(args.market)

    if not symbols:
        print("无监控标的")
        return

    kr_count = sum(1 for s in symbols if _is_kr_code(s))
    other_count = len(symbols) - kr_count
    print(f"监控 {len(symbols)} 只标的 (韩股 {kr_count} + 港美股 {other_count})")

    if args.loop > 0:
        signal.signal(signal.SIGINT, lambda *_: (print("\n停止监控"), sys.exit(0)))
        print(f"循环模式: 每 {args.loop}s 检查一次 (Ctrl+C 停止)\n")
        while True:
            run_once(symbols, mode)
            print(f"\n--- 下次检查: {args.loop}s 后 ---\n")
            time.sleep(args.loop)
    else:
        run_once(symbols, mode)


if __name__ == "__main__":
    main()
