#!/usr/bin/env python3
"""延迟实测 — 同时拉 Naver Finance + Yahoo Finance，记录两者的 "最后 tick 时间戳"
相对当前系统时间的滞后秒数，量化韩股数据的真实延迟差异。

写到 data/delay_check.csv，每 interval 秒采样一次。
市场闭市时也采样（用来确认收盘时两边是否都定格在收盘 tick）。

用法:
    python delay_check.py                               默认 000660，每 300 秒
    python delay_check.py --code 005930 --interval 60   1 分钟间隔
    python delay_check.py --once                        只跑一次
    python delay_check.py --summary                     读取现有 CSV 汇总统计
"""

from __future__ import annotations

import argparse
import csv
import json
import signal
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
CSV_PATH = DATA_DIR / "delay_check.csv"

CSV_FIELDS = [
    "sampled_at_local",
    "sampled_at_utc",
    "code",
    "market_status",
    "naver_price",
    "naver_price_usd",
    "naver_traded_at",
    "naver_lag_sec",
    "yahoo_price",
    "yahoo_price_usd",
    "yahoo_traded_at",
    "yahoo_lag_sec",
    "lag_delta_sec",
    "naver_after_hours_price",
    "naver_after_hours_price_usd",
    "naver_after_hours_traded_at",
]

_NAVER_REALTIME = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
_YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{code}.KS?interval=1m&range=1d"
_UA = "Mozilla/5.0"


def _req_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _parse_iso_utc(s: str) -> datetime:
    """解析 Naver 的 ISO 时间戳（含时区），返回 aware UTC datetime。"""
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def sample_once(code: str) -> dict:
    """对一只标的同时拉两个源，返回一行记录。"""
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now().astimezone()

    row = {k: "" for k in CSV_FIELDS}
    row["sampled_at_local"] = now_local.strftime("%Y-%m-%d %H:%M:%S%z")
    row["sampled_at_utc"] = now_utc.strftime("%Y-%m-%d %H:%M:%S")
    row["code"] = code

    try:
        from agent_reach.util.fx import get_rate
        krw_usd = get_rate("KRW", "USD")
    except Exception:
        krw_usd = 0.00068  # fallback

    # Naver
    try:
        n = _req_json(_NAVER_REALTIME.format(code=code))
        d = n["datas"][0]
        row["naver_price"] = d["closePriceRaw"]
        row["market_status"] = d.get("marketStatus", "")
        try:
            row["naver_price_usd"] = round(int(row["naver_price"]) * krw_usd, 2)
        except (TypeError, ValueError):
            pass
        nt = d.get("localTradedAt")
        if nt:
            row["naver_traded_at"] = nt
            row["naver_lag_sec"] = round((now_utc - _parse_iso_utc(nt)).total_seconds(), 1)
        over = d.get("overMarketPriceInfo") or {}
        if over:
            ah_price = str(over.get("overPrice", "")).replace(",", "")
            row["naver_after_hours_price"] = ah_price
            try:
                row["naver_after_hours_price_usd"] = round(int(ah_price) * krw_usd, 2)
            except (TypeError, ValueError):
                pass
            ah_t = over.get("localTradedAt")
            if ah_t:
                row["naver_after_hours_traded_at"] = ah_t
    except Exception as e:
        row["naver_price"] = f"ERR:{e}"

    # Yahoo
    try:
        y = _req_json(_YAHOO_CHART.format(code=code))
        meta = y["chart"]["result"][0]["meta"]
        row["yahoo_price"] = meta.get("regularMarketPrice")
        try:
            row["yahoo_price_usd"] = round(float(row["yahoo_price"]) * krw_usd, 2)
        except (TypeError, ValueError):
            pass
        yt_epoch = meta.get("regularMarketTime")
        if yt_epoch:
            yt_utc = datetime.fromtimestamp(yt_epoch, tz=timezone.utc)
            row["yahoo_traded_at"] = yt_utc.strftime("%Y-%m-%dT%H:%M:%S+00:00")
            row["yahoo_lag_sec"] = round((now_utc - yt_utc).total_seconds(), 1)
    except Exception as e:
        row["yahoo_price"] = f"ERR:{e}"

    # lag delta（Yahoo 落后多少秒 vs Naver）
    if isinstance(row["naver_lag_sec"], (int, float)) and isinstance(row["yahoo_lag_sec"], (int, float)):
        row["lag_delta_sec"] = round(row["yahoo_lag_sec"] - row["naver_lag_sec"], 1)

    return row


def append_row(row: dict) -> None:
    file_exists = CSV_PATH.exists()
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            w.writeheader()
        w.writerow(row)


def _fmt_lag(sec) -> str:
    if sec == "" or sec is None:
        return "--"
    if isinstance(sec, (int, float)):
        if abs(sec) < 120:
            return f"{sec:+.0f}s"
        if abs(sec) < 7200:
            return f"{sec/60:+.1f}m"
        return f"{sec/3600:+.2f}h"
    return str(sec)


def print_row(row: dict) -> None:
    price_n = row["naver_price"]
    price_y = row["yahoo_price"]
    price_n_usd = row.get("naver_price_usd", "")
    status = row["market_status"] or "?"
    ah = row["naver_after_hours_price"]
    ah_usd = row.get("naver_after_hours_price_usd", "")
    ah_str = (f" | 盘后 ₩{ah} (US${ah_usd})" if ah and ah_usd
              else f" | 盘后 ₩{ah}" if ah and not str(ah).startswith("ERR") else "")
    usd_str = f" US${price_n_usd}" if price_n_usd else ""
    print(
        f"[{row['sampled_at_local']}] {row['code']} {status} | "
        f"Naver ₩{price_n}{usd_str} (lag {_fmt_lag(row['naver_lag_sec'])}) | "
        f"Yahoo ₩{price_y} (lag {_fmt_lag(row['yahoo_lag_sec'])}) | "
        f"Δ={_fmt_lag(row['lag_delta_sec'])}{ah_str}"
    )


def run_loop(code: str, interval: int) -> None:
    def stop(signum, frame):
        print(f"\n[{datetime.now().strftime('%H:%M:%S')}] 停止采样。CSV: {CSV_PATH}")
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    print(f"开始采样: code={code} interval={interval}s → {CSV_PATH}")
    print("Ctrl+C 停止\n")

    while True:
        row = sample_once(code)
        append_row(row)
        print_row(row)
        time.sleep(interval)


def show_summary() -> None:
    if not CSV_PATH.exists():
        print("暂无数据，先跑一轮 --once 或不带 --summary。")
        return
    rows = []
    with open(CSV_PATH, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(r)

    by_status: dict[str, list[float]] = {}
    for r in rows:
        s = r["market_status"] or "?"
        try:
            delta = float(r["lag_delta_sec"])
        except (ValueError, TypeError):
            continue
        by_status.setdefault(s, []).append(delta)

    print(f"\n总采样数: {len(rows)}, CSV: {CSV_PATH}\n")
    print(f"{'市场状态':<12}{'样本数':>6}{'Δ 均值':>10}{'Δ 最小':>10}{'Δ 最大':>10}")
    for s, vals in by_status.items():
        avg = sum(vals) / len(vals)
        print(f"  {s:<10}{len(vals):>6}{_fmt_lag(avg):>10}"
              f"{_fmt_lag(min(vals)):>10}{_fmt_lag(max(vals)):>10}")
    print("\nΔ = Yahoo lag - Naver lag (正=Yahoo 更延迟)")


def main() -> None:
    p = argparse.ArgumentParser(description="Naver vs Yahoo 延迟实测")
    p.add_argument("--code", default="000660", help="韩股代码（默认 000660 SK하이닉스）")
    p.add_argument("--interval", type=int, default=300, help="采样间隔秒 (默认 300)")
    p.add_argument("--once", action="store_true", help="只跑一次")
    p.add_argument("--summary", action="store_true", help="汇总已有 CSV 统计")
    args = p.parse_args()

    if args.summary:
        show_summary()
        return

    if args.once:
        row = sample_once(args.code)
        append_row(row)
        print_row(row)
        return

    run_loop(args.code, args.interval)


if __name__ == "__main__":
    main()
