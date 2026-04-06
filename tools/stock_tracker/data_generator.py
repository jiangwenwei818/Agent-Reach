"""
Generate realistic synthetic OHLCV data when network is unavailable.
Prices calibrated to approximate real-world levels as of early 2026.
"""

import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from config import DATA_DIR

# Seed for reproducibility
random.seed(42)

# (start_price, annual_drift_pct, annual_vol_pct, trend_slope)
ASSET_PARAMS = {
    "CL=F":    {"price": 72.50,  "drift":  -5.0, "vol": 30.0, "name": "WTI Crude Oil"},
    "GC=F":    {"price": 3150.0, "drift":  12.0, "vol": 14.0, "name": "Gold"},
    "0883.HK": {"price": 19.40,  "drift":   8.0, "vol": 28.0, "name": "CNOOC HK"},
    "600115.SS":{"price": 4.35,  "drift":  -3.0, "vol": 25.0, "name": "China Eastern"},
    "601111.SS":{"price": 7.80,  "drift":  -2.0, "vol": 22.0, "name": "Air China"},
    "600029.SS":{"price": 9.10,  "drift":  -1.5, "vol": 22.0, "name": "China Southern"},
    "NVDA":    {"price": 118.0,  "drift":  35.0, "vol": 50.0, "name": "NVIDIA"},
    "BIDU":    {"price": 88.0,   "drift":  -8.0, "vol": 35.0, "name": "Baidu"},
    "9988.HK": {"price": 115.0,  "drift":  10.0, "vol": 32.0, "name": "Alibaba HK"},
}


def generate_ohlcv(ticker: str, days: int = 400) -> list[dict]:
    params = ASSET_PARAMS[ticker]
    price = params["price"]
    daily_drift = params["drift"] / 100 / 252
    daily_vol = params["vol"] / 100 / math.sqrt(252)

    end = datetime(2026, 4, 4)  # last trading day before 2026-04-06
    start = end - timedelta(days=int(days * 1.5))  # extra to filter weekends
    records = []
    current = price * (1 - params["drift"] / 100 * days / 252)
    current = max(current, price * 0.1)
    dt = start

    while dt <= end:
        if dt.weekday() < 5:  # Mon-Fri only
            # Geometric Brownian Motion step
            shock = random.gauss(0, 1)
            ret = daily_drift + daily_vol * shock
            current *= (1 + ret)
            current = max(current, 0.01)

            # Generate realistic intraday OHLC
            intraday_range = current * daily_vol * abs(random.gauss(0, 1)) * 2
            high = current + intraday_range * random.uniform(0.3, 0.7)
            low = current - intraday_range * random.uniform(0.3, 0.7)
            open_p = low + (high - low) * random.random()

            # Volume (rough estimate)
            base_vol = {
                "CL=F": 300000, "GC=F": 200000, "0883.HK": 50000000,
                "600115.SS": 80000000, "601111.SS": 60000000, "600029.SS": 70000000,
                "NVDA": 45000000, "BIDU": 3000000, "9988.HK": 15000000,
            }.get(ticker, 1000000)
            volume = int(base_vol * random.uniform(0.5, 2.0))

            records.append({
                "date": dt.strftime("%Y-%m-%d"),
                "open":  round(open_p, 4),
                "high":  round(high, 4),
                "low":   round(max(low, 0.01), 4),
                "close": round(current, 4),
                "volume": volume,
            })
        dt += timedelta(days=1)

    return records[-days:]  # return last N trading days


def generate_all():
    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    for ticker, params in ASSET_PARAMS.items():
        records = generate_ohlcv(ticker, days=365)
        safe = ticker.replace("=", "_").replace(".", "_")
        out = Path(DATA_DIR) / f"{safe}.json"
        data = {
            "ticker": ticker,
            "records": records,
            "fetched_at": datetime(2026, 4, 6).isoformat(),
            "source": "synthetic (network unavailable)",
        }
        with open(out, "w") as f:
            json.dump(data, f)
        last = records[-1]
        prev = records[-2] if len(records) > 1 else last
        pct = (last["close"] - prev["close"]) / prev["close"] * 100
        print(f"  {ticker:12s} OK  {len(records)} bars  "
              f"last_close={last['close']:>10.4f}  1d={pct:>+5.2f}%  date={last['date']}")


if __name__ == "__main__":
    print("[Data Generator] Generating synthetic market data ...")
    generate_all()
    print("[Done]\n")
