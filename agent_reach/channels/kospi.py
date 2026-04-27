# -*- coding: utf-8 -*-
"""KOSPI (韩股) — Naver Finance 实时行情 + 日/周/月/年 K 历史。

与 xueqiu channel 类似，面向 swing trader：
  * 实时价：polling.finance.naver.com (delayTime=0, 含盘后 15:40-18:00)
  * 历史 K 线：api.finance.naver.com/siseJson.naver (day/week/month)
  * 年 K：本地聚合自月 K

与大多数券商和 Yahoo 对比，Naver 对 KOSPI 是真实时（秒级），无 15 分钟延迟。
"""

from __future__ import annotations

import ast
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from typing import Any

from .base import Channel

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_TIMEOUT = 15

_NAVER_REALTIME = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
_NAVER_SISE = "https://api.finance.naver.com/siseJson.naver"


def _req(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
        return r.read().decode("utf-8")


def _parse_sise(raw: str) -> list[list]:
    """Naver siseJson 返回 JS 字面量，strip 空白后 ast.literal_eval。"""
    cleaned = re.sub(r"\s+", "", raw)
    cleaned = re.sub(r",\s*\]", "]", cleaned)
    return ast.literal_eval(cleaned)


def _normalize_code(code: str) -> str:
    """去掉 .KS / .KQ 后缀，Naver 只认 6 位数字代码。"""
    return code.split(".")[0].zfill(6)


class KospiChannel(Channel):
    name = "kospi"
    description = "韩国股市（KOSPI/KOSDAQ）实时行情 + 日/周/月/年 K 历史"
    backends = ["Naver Finance API"]
    tier = 0  # 免配置

    # ------------------------------------------------------------------ #
    # URL routing
    # ------------------------------------------------------------------ #

    def can_handle(self, url: str) -> bool:
        d = urllib.parse.urlparse(url).netloc.lower()
        return "finance.naver.com" in d

    # ------------------------------------------------------------------ #
    # Health check
    # ------------------------------------------------------------------ #

    def check(self, config=None):
        try:
            raw = _req(_NAVER_REALTIME.format(code="000660"))
            payload = json.loads(raw)
            if payload.get("datas"):
                return "ok", "Naver Finance API 可用（实时 + 日/周/月 K）"
            return "warn", "API 响应异常（空数据）"
        except Exception as e:
            return "warn", f"Naver Finance API 连接失败：{e}"

    # ------------------------------------------------------------------ #
    # Data-fetching methods
    # ------------------------------------------------------------------ #

    def get_realtime(self, code: str, include_fx: bool = False) -> dict:
        """获取实时行情（含盘后）。

        Args:
            code: 6 位韩股代码，如 "000660" (SK하이닉스)、"005930" (삼성전자)，
                  支持带后缀 "000660.KS"
            include_fx: True 时附带 KRW→HKD/USD/CNY 汇率换算（price_hkd/price_usd/price_cny
                       三个额外字段; 盘后价同样换算）。默认 False 避免多一次 FX 请求。

        Returns a dict with keys:
          code, name, price, change, change_pct, open, high, low, volume,
          traded_at, market_status, currency, after_hours (盘后子 dict)
          若 include_fx=True, 额外: price_hkd, price_usd, price_cny, fx (汇率子 dict)
        """
        code = _normalize_code(code)
        raw = _req(_NAVER_REALTIME.format(code=code))
        payload = json.loads(raw)
        if not payload.get("datas"):
            raise ValueError(f"no data for {code}")
        d = payload["datas"][0]

        result = {
            "code": code,
            "name": d.get("stockName", ""),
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
                "price": int(str(over["overPrice"]).replace(",", "")),
                "change_pct": float(over["fluctuationsRatio"]),
                "traded_at": over.get("localTradedAt"),
                "session": over.get("tradingSessionType"),
                "status": over.get("overMarketStatus"),
            }

        if include_fx:
            from ..util import fx as _fx
            krw_hkd = _fx.get_rate("KRW", "HKD")
            krw_usd = _fx.get_rate("KRW", "USD")
            krw_cny = _fx.get_rate("KRW", "CNY")
            result["price_hkd"] = round(result["price"] * krw_hkd, 2)
            result["price_usd"] = round(result["price"] * krw_usd, 2)
            result["price_cny"] = round(result["price"] * krw_cny, 2)
            result["fx"] = {
                "KRW_HKD": krw_hkd,
                "KRW_USD": krw_usd,
                "KRW_CNY": krw_cny,
            }
            if "after_hours" in result:
                ah_price = result["after_hours"]["price"]
                result["after_hours"]["price_hkd"] = round(ah_price * krw_hkd, 2)
                result["after_hours"]["price_usd"] = round(ah_price * krw_usd, 2)
                result["after_hours"]["price_cny"] = round(ah_price * krw_cny, 2)

        return result

    def get_history(
        self,
        code: str,
        timeframe: str = "day",
        start: str = "20200101",
        end: str | None = None,
    ) -> list[dict]:
        """获取历史 OHLCV。

        Args:
            code: 韩股代码
            timeframe: "day" / "week" / "month"
            start: 起始日期 YYYYMMDD
            end: 结束日期 YYYYMMDD，默认今天

        Returns a list of dicts with keys:
          date (YYYYMMDD), open, high, low, close, volume, foreign_pct
        """
        if timeframe not in ("day", "week", "month"):
            raise ValueError(f"unsupported timeframe: {timeframe}")
        code = _normalize_code(code)
        if end is None:
            from datetime import datetime
            end = datetime.now().strftime("%Y%m%d")

        params = urllib.parse.urlencode({
            "symbol": code,
            "requestType": "1",
            "startTime": start,
            "endTime": end,
            "timeframe": timeframe,
        })
        data = _parse_sise(_req(f"{_NAVER_SISE}?{params}"))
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

    def get_yearly(self, code: str, start_year: int = 2015) -> list[dict]:
        """获取年 K（从月 K 本地聚合）。

        Args:
            code: 韩股代码
            start_year: 起始年份，默认 2015

        Returns a list of dicts with keys:
          date (YYYY1231), open, high, low, close, volume, foreign_pct
        """
        from datetime import datetime
        monthly = self.get_history(
            code, "month",
            start=f"{start_year}0101",
            end=datetime.now().strftime("%Y%m%d"),
        )
        by_year: dict[str, list[dict]] = defaultdict(list)
        for r in monthly:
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

    def verify_code(self, code: str) -> dict | None:
        """验证代码是否有效（通过 realtime 端点 ping 一次）。

        Args:
            code: 6 位韩股代码

        Returns the stock name+code dict if valid, else None.
        """
        try:
            r = self.get_realtime(code)
            return {"code": r["code"], "name": r["name"], "market": "KOSPI/KOSDAQ"}
        except Exception:
            return None
