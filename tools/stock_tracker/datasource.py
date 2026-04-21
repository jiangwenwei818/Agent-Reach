#!/usr/bin/env python3
"""数据源抽象层 — 腾讯(港美股) + 新浪(期货) + Yahoo(兜底).

优先级:
  港股/美股 → 腾讯 (218ms, 实时)
  期货/商品 → 新浪 (120ms, 实时秒级)
  指数/其他 → 新浪 → Yahoo (兜底)

用法:
    from datasource import quote, quotes, price, prices
    q = quote("0100.HK")       # → tencent
    q = quote("NVDA")          # → tencent
    q = quote("CL=F")          # → sina (实时!)
    q = quote("GC=F")          # → sina
    q = quote("^HSI")          # → sina → yahoo
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
WATCHLIST_PATH = DATA_DIR / "watchlist.json"

# Yahoo symbol → 新浪期货代码映射
_SINA_FUTURES_MAP = {
    "CL=F": ("hf_CL", "WTI原油"),
    "BZ=F": ("hf_OIL", "布伦特原油"),
    "GC=F": ("hf_GC", "黄金"),
    "SI=F": ("hf_SI", "白银"),
    "HG=F": ("hf_HG", "铜"),
    "NG=F": ("hf_NG", "天然气"),
}

# Yahoo symbol → 新浪指数代码映射
_SINA_INDEX_MAP = {
    "^HSI": ("int_hangseng", "恒生指数"),
    "^IXIC": ("int_nasdaq", "纳斯达克"),
    "^GSPC": ("int_sp500", "标普500"),
    "^DJI": ("int_dji", "道琼斯"),
    "^FTSE": ("int_ftse", "富时100"),
    "^N225": ("int_nikkei", "日经225"),
}


# ------------------------------------------------------------------ #
# 腾讯 API (港股/美股)
# ------------------------------------------------------------------ #

def _tencent_hk(code: str) -> dict | None:
    """港股实时. code = '00700' (5 位)."""
    url = f"https://qt.gtimg.cn/q=hk{code}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
        p = raw.split("~")
        if len(p) < 40 or not p[3]:
            return None
        price = float(p[3])
        prev = float(p[4]) if p[4] else 0
        return {
            "source": "tencent",
            "name": p[1],
            "symbol": f"{code}.HK",
            "price": price,
            "prev_close": prev,
            "open": float(p[5]) if p[5] else 0,
            "volume": int(float(p[6])) if p[6] else 0,
            "high": float(p[33]) if p[33] else 0,
            "low": float(p[34]) if p[34] else 0,
            "time": p[30] if len(p) > 30 else "",
            "change_pct": (price - prev) / prev * 100 if prev else 0,
        }
    except Exception:
        return None


def _tencent_us(code: str) -> dict | None:
    """美股实时. code = 'NVDA'."""
    url = f"https://qt.gtimg.cn/q=us{code}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
        p = raw.split("~")
        if len(p) < 20 or not p[3]:
            return None
        price = float(p[3])
        prev = float(p[4]) if p[4] else 0
        return {
            "source": "tencent",
            "name": p[1],
            "symbol": code,
            "price": price,
            "prev_close": prev,
            "open": float(p[5]) if p[5] else 0,
            "volume": int(float(p[6])) if p[6] else 0,
            "high": 0,
            "low": 0,
            "time": p[25] if len(p) > 25 else "",
            "change_pct": (price - prev) / prev * 100 if prev else 0,
        }
    except Exception:
        return None


# ------------------------------------------------------------------ #
# 新浪 API (期货/指数 — 实时秒级)
# ------------------------------------------------------------------ #

def _sina_futures(sina_code: str, name: str, symbol: str) -> dict | None:
    """新浪期货实时. sina_code = 'hf_CL'."""
    url = f"https://hq.sinajs.cn/list={sina_code}"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://finance.sina.com.cn",
        })
        raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
        content = raw.split('"')[1] if '"' in raw else ""
        if not content:
            return None
        p = content.split(",")
        if len(p) < 7 or not p[0]:
            return None
        price = float(p[0])
        prev = float(p[5]) if p[5] else 0
        high = float(p[3]) if p[3] else 0
        low = float(p[4]) if p[4] else 0
        time_str = p[6] if len(p) > 6 else ""
        return {
            "source": "sina",
            "name": name,
            "symbol": symbol,
            "price": price,
            "prev_close": prev,
            "open": 0,
            "volume": 0,
            "high": high,
            "low": low,
            "time": time_str,
            "change_pct": (price - prev) / prev * 100 if prev else 0,
        }
    except Exception:
        return None


def _sina_index(sina_code: str, name: str, symbol: str) -> dict | None:
    """新浪指数实时."""
    url = f"https://hq.sinajs.cn/list={sina_code}"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://finance.sina.com.cn",
        })
        raw = urllib.request.urlopen(req, timeout=8).read().decode("gbk")
        content = raw.split('"')[1] if '"' in raw else ""
        if not content:
            return None
        p = content.split(",")
        if len(p) < 3 or not p[1]:
            return None
        # 指数格式: 名称,当前,涨跌额,...
        price = float(p[1])
        change = float(p[2]) if p[2] else 0
        prev = price - change
        return {
            "source": "sina",
            "name": name,
            "symbol": symbol,
            "price": price,
            "prev_close": prev,
            "open": 0,
            "volume": 0,
            "high": 0,
            "low": 0,
            "time": "",
            "change_pct": (price - prev) / prev * 100 if prev else 0,
        }
    except Exception:
        return None


# ------------------------------------------------------------------ #
# Yahoo API (最后兜底)
# ------------------------------------------------------------------ #

def _yahoo(symbol: str) -> dict | None:
    """Yahoo Finance 最后兜底."""
    url = (f"https://query1.finance.yahoo.com/v7/finance/spark"
           f"?symbols={symbol}&range=1d&interval=1d")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        meta = d["spark"]["result"][0]["response"][0]["meta"]
        price = meta.get("regularMarketPrice", 0)
        prev = meta.get("previousClose", 0)
        names = {}
        if WATCHLIST_PATH.exists():
            with WATCHLIST_PATH.open(encoding="utf-8") as f:
                names = json.load(f)
        return {
            "source": "yahoo",
            "name": names.get(symbol, symbol),
            "symbol": symbol,
            "price": price,
            "prev_close": prev,
            "open": meta.get("regularMarketOpen", 0) or price,
            "volume": meta.get("regularMarketVolume", 0) or 0,
            "high": meta.get("regularMarketDayHigh", 0) or price,
            "low": meta.get("regularMarketDayLow", 0) or price,
            "time": "",
            "change_pct": (price - prev) / prev * 100 if prev else 0,
        }
    except Exception:
        return None


# ------------------------------------------------------------------ #
# 统一路由
# ------------------------------------------------------------------ #

def quote(symbol: str) -> dict | None:
    """获取报价. 自动路由: 腾讯(港美股) → 新浪(期货/指数) → Yahoo(兜底)."""

    # 1. 期货 → 新浪优先
    if symbol in _SINA_FUTURES_MAP:
        sina_code, name = _SINA_FUTURES_MAP[symbol]
        result = _sina_futures(sina_code, name, symbol)
        if result and result.get("price"):
            return result
        return _yahoo(symbol)

    # 2. 指数 → 新浪优先
    if symbol in _SINA_INDEX_MAP:
        sina_code, name = _SINA_INDEX_MAP[symbol]
        result = _sina_index(sina_code, name, symbol)
        if result and result.get("price"):
            return result
        return _yahoo(symbol)

    # 3. 港股 → 腾讯
    if symbol.endswith(".HK"):
        code = symbol.replace(".HK", "").zfill(5)
        result = _tencent_hk(code)
        if result and result.get("price"):
            return result
        return _yahoo(symbol)

    # 4. 美股 → 腾讯
    if not any(symbol.endswith(s) for s in [".SS", ".SZ", ".KS", ".KQ"]):
        if "=" not in symbol and not symbol.startswith("^"):
            result = _tencent_us(symbol)
            if result and result.get("price"):
                return result
            return _yahoo(symbol)

    # 5. 其他 → Yahoo
    return _yahoo(symbol)


def quotes(symbols: list[str]) -> dict[str, dict]:
    """批量获取报价."""
    return {sym: r for sym in symbols if (r := quote(sym))}


def price(symbol: str) -> float:
    """只获取价格."""
    r = quote(symbol)
    return r["price"] if r else 0.0


def prices(symbols: list[str]) -> dict[str, float]:
    """批量获取价格."""
    return {sym: r["price"] for sym, r in quotes(symbols).items()}


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import sys
    import time
    test_symbols = sys.argv[1:] or [
        "0100.HK", "9992.HK", "3690.HK", "0700.HK", "9988.HK",
        "NVDA", "SNDK", "OKLO", "PLTR", "GOOGL", "BABA",
        "CL=F", "BZ=F", "GC=F", "SI=F",
        "^HSI", "^IXIC",
    ]
    from datetime import datetime
    print(f"=== 数据源测试 ({datetime.now().strftime('%H:%M:%S')}) ===\n")
    print(f"{'标的':<12} {'来源':<8} {'价格':>10} {'涨跌%':>8} {'名称':<16} {'耗时':>6}")
    print("─" * 70)
    for sym in test_symbols:
        t1 = time.time()
        r = quote(sym)
        ms = (time.time() - t1) * 1000
        if r:
            print(f"{sym:<12} {r['source']:<8} ${r['price']:>9.2f} "
                  f"{r['change_pct']:>+7.2f}% {r['name']:<16} {ms:>4.0f}ms")
        else:
            print(f"{sym:<12} FAILED")
