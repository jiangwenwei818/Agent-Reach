"""Data fetcher — pulls historical OHLCV from yfinance."""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import yfinance as yf

from config import DATA_DIR, LOOKBACK_DAYS, SYMBOLS


def fetch_symbol(ticker: str, days: int = LOOKBACK_DAYS) -> dict:
    end = datetime.today()
    start = end - timedelta(days=days)
    try:
        df = yf.download(ticker, start=start.strftime("%Y-%m-%d"),
                         end=end.strftime("%Y-%m-%d"), progress=False, auto_adjust=True)
        if df.empty:
            return {"error": "no data"}
        # Flatten multi-level columns if present
        if isinstance(df.columns, __import__("pandas").MultiIndex):
            df.columns = df.columns.get_level_values(0)
        records = []
        for idx, row in df.iterrows():
            records.append({
                "date": idx.strftime("%Y-%m-%d"),
                "open":  round(float(row["Open"]),  4),
                "high":  round(float(row["High"]),  4),
                "low":   round(float(row["Low"]),   4),
                "close": round(float(row["Close"]), 4),
                "volume": int(row["Volume"]) if row["Volume"] == row["Volume"] else 0,
            })
        return {"ticker": ticker, "records": records, "fetched_at": end.isoformat()}
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def fetch_all():
    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    results = {}
    network_ok = True
    for ticker, meta in SYMBOLS.items():
        print(f"  Fetching {ticker} ({meta['name']}) ...")
        data = fetch_symbol(ticker)
        if "error" in data and ("no data" in data["error"] or network_ok):
            network_ok = False

        safe = ticker.replace("=", "_").replace(".", "_")
        out = Path(DATA_DIR) / f"{safe}.json"
        with open(out, "w") as f:
            json.dump(data, f)

        if "error" in data or not data.get("records"):
            results[ticker] = f"NETWORK_FAIL: {data.get('error','no data')}"
        else:
            n = len(data["records"])
            last = data["records"][-1] if data["records"] else {}
            results[ticker] = f"OK  {n} bars  last_close={last.get('close','?')}  date={last.get('date','?')}"

    # If all failed, fall back to synthetic data
    if all("NETWORK_FAIL" in v or "ERROR" in v for v in results.values()):
        print("\n  [WARN] Network unavailable — falling back to synthetic data")
        from data_generator import generate_all
        generate_all()
        # Re-read results
        for ticker in SYMBOLS:
            safe = ticker.replace("=", "_").replace(".", "_")
            path = Path(DATA_DIR) / f"{safe}.json"
            if path.exists():
                with open(path) as f:
                    d = json.load(f)
                recs = d.get("records", [])
                if recs:
                    last = recs[-1]
                    results[ticker] = f"SYNTHETIC  {len(recs)} bars  last_close={last['close']}  date={last['date']}"
    return results


def load_symbol(ticker: str) -> list[dict]:
    safe = ticker.replace("=", "_").replace(".", "_")
    path = Path(DATA_DIR) / f"{safe}.json"
    if not path.exists():
        return []
    with open(path) as f:
        d = json.load(f)
    return d.get("records", [])
