# -*- coding: utf-8 -*-
"""FX rate lookup via Yahoo Finance, with in-process cache.

Usage:
    from agent_reach.util.fx import convert, get_rate
    convert(1_136_000, "KRW", "HKD")   # ≈ 6020.8
    get_rate("KRW", "USD")             # ≈ 0.00068
"""

from __future__ import annotations

import json
import urllib.request
from typing import Optional

_UA = "Mozilla/5.0"

_FALLBACK: dict[str, float] = {
    "KRWHKD": 0.0053,
    "KRWUSD": 0.00068,
    "KRWCNY": 0.0049,
    "HKDUSD": 0.128,
    "HKDCNY": 0.92,
    "USDHKD": 7.80,
    "USDCNY": 7.20,
    "HKDKRW": 188.0,
    "USDKRW": 1470.0,
}

_cache: dict[str, float] = {}


def _yahoo(pair: str) -> Optional[float]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{pair}?interval=1d&range=5d"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read())
        return float(d["chart"]["result"][0]["meta"]["regularMarketPrice"])
    except Exception:
        return None


def get_rate(from_ccy: str, to_ccy: str) -> float:
    """取 from→to 汇率。优先 Yahoo, 失败走 _FALLBACK。"""
    from_ccy = from_ccy.upper()
    to_ccy = to_ccy.upper()
    if from_ccy == to_ccy:
        return 1.0

    key = f"{from_ccy}{to_ccy}"
    if key in _cache:
        return _cache[key]

    rate = _yahoo(f"{key}=X")
    if rate is None:
        inv = _yahoo(f"{to_ccy}{from_ccy}=X")
        if inv is not None and inv != 0:
            rate = 1.0 / inv
    if rate is None:
        rate = _FALLBACK.get(key) or (
            1.0 / _FALLBACK[f"{to_ccy}{from_ccy}"]
            if f"{to_ccy}{from_ccy}" in _FALLBACK
            else 1.0
        )

    _cache[key] = rate
    return rate


def convert(amount: float, from_ccy: str, to_ccy: str) -> float:
    return amount * get_rate(from_ccy, to_ccy)


def clear_cache() -> None:
    """Force next get_rate() call to refetch from Yahoo."""
    _cache.clear()
