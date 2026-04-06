#!/usr/bin/env python3
"""股票数据采集 — 从 Yahoo Finance 拉取行情并追加到 CSV。"""

from __future__ import annotations

import csv
import json
import os
import urllib.request
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

SYMBOLS = {
    "2513.HK": "智谱",
    "0100.HK": "MiniMax",
    "0700.HK": "腾讯",
    "9988.HK": "阿里巴巴",
    "NVDA": "英伟达",
    "MSFT": "微软",
    "GOOGL": "谷歌",
}

CSV_PATH = DATA_DIR / "daily.csv"
CSV_FIELDS = [
    "date", "symbol", "name", "open", "high", "low", "close",
    "volume", "prev_close", "change_pct",
]


def fetch_history(symbol: str, range_: str = "5d") -> list[dict]:
    """拉取历史数据，返回多条记录。range_ 可选: 5d, 1mo, 3mo, 6mo, 1y"""
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        f"?interval=1d&range={range_}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
    except Exception as e:
        print(f"  [!] {symbol} 请求失败: {e}")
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
            "name": SYMBOLS.get(symbol, symbol),
            "open": _round(quote["open"][i]),
            "high": _round(quote["high"][i]),
            "low": _round(quote["low"][i]),
            "close": _round(c),
            "volume": quote["volume"][i] or 0,
            "prev_close": _round(prev),
            "change_pct": _round((c - prev) / prev * 100) if prev else None,
        })
    return rows


def _round(v, n=2):
    return round(v, n) if v is not None else None


def _load_existing_keys() -> set[str]:
    """读取已有记录的 (date, symbol) 避免重复。"""
    keys = set()
    if CSV_PATH.exists():
        with open(CSV_PATH, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                keys.add(f"{row['date']}|{row['symbol']}")
    return keys


def run():
    import sys
    # 支持 --init 参数，拉 3 个月历史数据初始化
    init_mode = "--init" in sys.argv
    range_ = "3mo" if init_mode else "5d"

    existing = _load_existing_keys()
    file_exists = CSV_PATH.exists()

    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            writer.writeheader()

        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        mode_str = "初始化(3个月)" if init_mode else "日常采集"
        print(f"[{now}] {mode_str} — {len(SYMBOLS)} 只标的...")

        total_new = 0
        for symbol in SYMBOLS:
            rows = fetch_history(symbol, range_)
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
                print(f"  ✓ {latest['name']} ({symbol}): {latest['close']} ({chg}) [+{new}条新数据]")
            else:
                print(f"  ✗ {symbol}: 无数据")
            total_new += new

    print(f"\n新增 {total_new} 条记录，数据文件: {CSV_PATH}")


if __name__ == "__main__":
    run()
