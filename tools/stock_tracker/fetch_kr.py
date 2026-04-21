#!/usr/bin/env python3
"""韩股数据采集 — Naver Finance 实时行情 + 日/周/月 K 历史 OHLCV。

数据源:
    实时: polling.finance.naver.com (delayTime=0, 含盘后 15:40-18:00)
    历史: api.finance.naver.com/siseJson.naver (day/week/month)
    年 K: 本地聚合自月 K

用法:
    python fetch_kr.py 000660                           查看 SK하이닉스 实时行情
    python fetch_kr.py 000660 --timeframe day           最近日 K
    python fetch_kr.py 000660 --timeframe month         月 K
    python fetch_kr.py 000660 --timeframe year          年 K (本地聚合)
    python fetch_kr.py 000660 --timeframe day --save    保存到 CSV
    python fetch_kr.py --all --timeframe day --save     批量采集 watchlist
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

WATCHLIST_PATH = DATA_DIR / "kr_watchlist.json"
CSV_PATHS = {
    "day": DATA_DIR / "kr_daily.csv",
    "week": DATA_DIR / "kr_weekly.csv",
    "month": DATA_DIR / "kr_monthly.csv",
    "year": DATA_DIR / "kr_yearly.csv",
}
CSV_FIELDS = ["date", "code", "name", "open", "high", "low", "close", "volume", "foreign_pct"]

NAVER_REALTIME = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
NAVER_SISE = "https://api.finance.naver.com/siseJson.naver"

DEFAULT_WATCHLIST = {
    "000660": "SK하이닉스",
    "005930": "삼성전자",
}


def _req(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8")


def load_watchlist() -> dict[str, str]:
    if WATCHLIST_PATH.exists():
        return json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    WATCHLIST_PATH.write_text(
        json.dumps(DEFAULT_WATCHLIST, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return dict(DEFAULT_WATCHLIST)


def get_realtime(code: str) -> dict:
    """拉取实时行情 (含盘后交易)。"""
    raw = _req(NAVER_REALTIME.format(code=code))
    payload = json.loads(raw)
    if not payload.get("datas"):
        raise ValueError(f"no data for {code}")
    d = payload["datas"][0]

    result = {
        "code": code,
        "name": d["stockName"],
        "price": int(d["closePriceRaw"]),
        "change": int(d["compareToPreviousClosePriceRaw"]),
        "change_pct": float(d["fluctuationsRatioRaw"]),
        "open": int(d["openPriceRaw"]),
        "high": int(d["highPriceRaw"]),
        "low": int(d["lowPriceRaw"]),
        "volume": int(d["accumulatedTradingVolumeRaw"]),
        "traded_at": d.get("localTradedAt"),
        "market_status": d.get("marketStatus"),
        "currency": d.get("currencyType", {}).get("code", "KRW"),
    }

    over = d.get("overMarketPriceInfo")
    if over:
        result["after_hours"] = {
            "price": int(over["overPrice"].replace(",", "")),
            "change_pct": float(over["fluctuationsRatio"]),
            "traded_at": over.get("localTradedAt"),
            "session": over.get("tradingSessionType"),
            "status": over.get("overMarketStatus"),
        }
    return result


def _parse_sise(raw: str) -> list[list]:
    """Naver siseJson 返回的是 JS 字面量 (带空白/换行), 用 ast.literal_eval 解析。"""
    cleaned = re.sub(r"\s+", "", raw)
    cleaned = re.sub(r",\s*\]", "]", cleaned)
    return ast.literal_eval(cleaned)


def get_history(
    code: str,
    timeframe: str = "day",
    start: str = "20200101",
    end: str | None = None,
) -> list[dict]:
    """拉取历史 OHLCV。

    timeframe: day | week | month
    start/end: YYYYMMDD
    """
    if timeframe not in ("day", "week", "month"):
        raise ValueError(f"unsupported timeframe: {timeframe}")
    if end is None:
        end = datetime.now().strftime("%Y%m%d")

    params = urllib.parse.urlencode({
        "symbol": code,
        "requestType": "1",
        "startTime": start,
        "endTime": end,
        "timeframe": timeframe,
    })
    raw = _req(f"{NAVER_SISE}?{params}")
    data = _parse_sise(raw)
    if not data or len(data) < 2:
        return []

    rows = []
    for row in data[1:]:
        rows.append({
            "date": str(row[0]),
            "open": int(row[1]),
            "high": int(row[2]),
            "low": int(row[3]),
            "close": int(row[4]),
            "volume": int(row[5]),
            "foreign_pct": float(row[6]) if len(row) > 6 and row[6] is not None else None,
        })
    return rows


def aggregate_yearly(monthly_rows: list[dict]) -> list[dict]:
    """从月 K 聚合年 K。"""
    by_year: dict[str, list[dict]] = defaultdict(list)
    for r in monthly_rows:
        by_year[r["date"][:4]].append(r)

    yearly = []
    for year, months in sorted(by_year.items()):
        months = sorted(months, key=lambda x: x["date"])
        yearly.append({
            "date": f"{year}1231",
            "open": months[0]["open"],
            "high": max(m["high"] for m in months),
            "low": min(m["low"] for m in months),
            "close": months[-1]["close"],
            "volume": sum(m["volume"] for m in months),
            "foreign_pct": months[-1]["foreign_pct"],
        })
    return yearly


def save_rows(
    rows: list[dict],
    timeframe: str,
    code: str,
    name: str,
) -> int:
    """追加写入对应时间框架的 CSV，按 (date, code) 去重。"""
    path = CSV_PATHS[timeframe]
    existing_keys: set[str] = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                existing_keys.add(f"{r['date']}|{r['code']}")

    file_exists = path.exists()
    added = 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            w.writeheader()
        for r in rows:
            key = f"{r['date']}|{code}"
            if key in existing_keys:
                continue
            w.writerow({
                "date": r["date"],
                "code": code,
                "name": name,
                "open": r["open"],
                "high": r["high"],
                "low": r["low"],
                "close": r["close"],
                "volume": r["volume"],
                "foreign_pct": r.get("foreign_pct"),
            })
            existing_keys.add(key)
            added += 1
    return added


def _fmt_krw(n: int) -> str:
    return f"₩{n:,}"


def _fx_rates():
    """懒加载 KRW→HKD/USD 汇率, 失败返回 None (显示时跳过换算)。"""
    try:
        from agent_reach.util.fx import get_rate
        return get_rate("KRW", "HKD"), get_rate("KRW", "USD")
    except Exception:
        return None, None


def _fmt_fx(n: int, hkd_rate, usd_rate) -> str:
    if hkd_rate is None or usd_rate is None:
        return ""
    return f" ≈ HK${n*hkd_rate:,.2f} / US${n*usd_rate:,.2f}"


def _print_realtime(r: dict) -> None:
    hkd_rate, usd_rate = _fx_rates()
    sign = "▲" if r["change"] > 0 else ("▼" if r["change"] < 0 else "=")
    print(f"\n[{r['name']} {r['code']}]  {r['market_status']}  last={r['traded_at']}")
    print(f"  收盘: {_fmt_krw(r['price'])}{_fmt_fx(r['price'], hkd_rate, usd_rate)}  "
          f"{sign} {r['change']:+,} ({r['change_pct']:+.2f}%)")
    print(f"  OHLCV: O={_fmt_krw(r['open'])}  H={_fmt_krw(r['high'])}  "
          f"L={_fmt_krw(r['low'])}  V={r['volume']:,}")
    if "after_hours" in r:
        ah = r["after_hours"]
        s = "▲" if ah["change_pct"] > 0 else ("▼" if ah["change_pct"] < 0 else "=")
        print(f"  盘后 [{ah['session']} / {ah['status']}]: "
              f"{_fmt_krw(ah['price'])}{_fmt_fx(ah['price'], hkd_rate, usd_rate)}  "
              f"{s} {ah['change_pct']:+.2f}%  @ {ah['traded_at']}")


def _print_rows(rows: list[dict], code: str, name: str, timeframe: str, head: int = 10) -> None:
    label = {"day": "日 K", "week": "周 K", "month": "月 K", "year": "年 K"}[timeframe]
    print(f"\n[{name} {code}] {label} — 共 {len(rows)} 根")
    tail = rows[-head:]
    print(f"  {'date':<10} {'open':>10} {'high':>10} {'low':>10} {'close':>10} {'volume':>14} {'foreign%':>8}")
    for r in tail:
        fp = f"{r['foreign_pct']:.2f}" if r.get("foreign_pct") is not None else "—"
        print(f"  {r['date']:<10} {r['open']:>10,} {r['high']:>10,} "
              f"{r['low']:>10,} {r['close']:>10,} {r['volume']:>14,} {fp:>8}")
    # 最新收盘 USD 换算
    if rows:
        hkd_rate, usd_rate = _fx_rates()
        if hkd_rate and usd_rate:
            latest = rows[-1]
            print(f"  最新收盘 ₩{latest['close']:,}{_fmt_fx(latest['close'], hkd_rate, usd_rate)}")


def run_single(code: str, name: str, timeframe: str, start: str, end: str | None, save: bool) -> None:
    if timeframe == "realtime":
        _print_realtime(get_realtime(code))
        return

    if timeframe == "year":
        rows = aggregate_yearly(get_history(code, "month", start, end))
    else:
        rows = get_history(code, timeframe, start, end)

    _print_rows(rows, code, name, timeframe)
    if save and rows:
        added = save_rows(rows, timeframe, code, name)
        print(f"  ✓ 保存 {added} 条新记录 → {CSV_PATHS[timeframe]}")


def main() -> None:
    p = argparse.ArgumentParser(description="韩股数据采集 (Naver Finance)")
    p.add_argument("code", nargs="?", help="股票代码, 如 000660 (SK하이닉스)")
    p.add_argument("--all", action="store_true", help="跑 watchlist 中全部标的")
    p.add_argument(
        "--timeframe",
        choices=["realtime", "day", "week", "month", "year"],
        default="realtime",
    )
    p.add_argument("--start", default="20200101", help="起始日期 YYYYMMDD")
    p.add_argument("--end", default=None, help="结束日期 YYYYMMDD (默认今天)")
    p.add_argument("--save", action="store_true", help="保存到 CSV")
    args = p.parse_args()

    watchlist = load_watchlist()

    if args.all:
        codes = list(watchlist.items())
    elif args.code:
        codes = [(args.code, watchlist.get(args.code, args.code))]
    else:
        p.error("需要指定 code 或 --all")

    for code, name in codes:
        try:
            run_single(code, name, args.timeframe, args.start, args.end, args.save)
        except Exception as e:
            print(f"  ✗ {code} {name}: {e}")


if __name__ == "__main__":
    main()
