"""Stock tracker configuration — tracked symbols and strategy definitions."""

SYMBOLS = {
    # Commodities
    "CL=F":    {"name": "WTI Crude Oil",  "group": "commodity",  "source": "yfinance"},
    "GC=F":    {"name": "Gold",           "group": "commodity",  "source": "yfinance"},
    # Chinese Oil
    "0883.HK": {"name": "CNOOC",          "group": "cn_oil",     "source": "yfinance"},
    # Chinese Airlines
    "600115.SS": {"name": "China Eastern","group": "cn_airline", "source": "yfinance"},
    "601111.SS": {"name": "Air China",    "group": "cn_airline", "source": "yfinance"},
    "600029.SS": {"name": "China Southern","group":"cn_airline", "source": "yfinance"},
    # AI / Tech
    "NVDA":    {"name": "NVIDIA",         "group": "ai_tech",    "source": "yfinance"},
    "BIDU":    {"name": "Baidu",          "group": "ai_tech",    "source": "yfinance"},
    "9988.HK": {"name": "Alibaba HK",    "group": "ai_tech",    "source": "yfinance"},
}

STRATEGIES = [
    "oil_airline_hedge",
    "oil_momentum",
    "rsi_mean_reversion",
    "macd_trend",
    "bollinger_mean_reversion",
    "gold_safe_haven",
]

DATA_DIR = "tools/stock_tracker/data"
LOOKBACK_DAYS = 365
