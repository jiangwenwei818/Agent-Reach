#!/usr/bin/env python3
"""数据存储层 — SQLite 单文件存储所有历史数据.

表:
  market_scans    每日市场扫描异常信号
  macro_daily     每日原油/黄金/指数
  ipo_reports     IPO 研究报告
  portfolio_snap  每日持仓快照
  alert_history   告警触发历史

用法:
    from datastore import db
    db.save_scan("us", [...])
    db.save_macro(wti=93.4, gold=4800, ...)
    db.save_ipo_report("OKLO", report_text, rating="⭐⭐⭐⭐")
    db.query_scans("us", days=7)
    db.query_macro(days=30)
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "stock_tracker.db"
DB_PATH.parent.mkdir(exist_ok=True)


class DataStore:
    def __init__(self, db_path: str = str(DB_PATH)):
        self.db_path = db_path
        self._init_tables()

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_tables(self):
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS market_scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_time TEXT NOT NULL,
                    market TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    name TEXT,
                    price REAL,
                    change_pct REAL,
                    market_cap REAL,
                    week_pct REAL,
                    month_pct REAL,
                    signal TEXT
                );

                CREATE TABLE IF NOT EXISTS macro_daily (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    wti REAL,
                    brent REAL,
                    gold REAL,
                    silver REAL,
                    hsi REAL,
                    nasdaq REAL,
                    spy REAL,
                    dxy REAL
                );

                CREATE TABLE IF NOT EXISTS ipo_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    name TEXT,
                    market TEXT,
                    ipo_price REAL,
                    current_price REAL,
                    analyzed_at TEXT NOT NULL,
                    report_text TEXT,
                    rating TEXT,
                    ah_discount REAL,
                    checklist_score REAL,
                    days_listed INTEGER
                );

                CREATE TABLE IF NOT EXISTS portfolio_snap (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    total_value REAL,
                    total_pnl REAL,
                    positions TEXT
                );

                CREATE TABLE IF NOT EXISTS alert_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_time TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    rule_name TEXT,
                    price REAL,
                    message TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_scans_time ON market_scans(scan_time);
                CREATE INDEX IF NOT EXISTS idx_scans_symbol ON market_scans(symbol);
                CREATE INDEX IF NOT EXISTS idx_macro_time ON macro_daily(timestamp);
                CREATE INDEX IF NOT EXISTS idx_ipo_symbol ON ipo_reports(symbol);
                CREATE INDEX IF NOT EXISTS idx_snap_date ON portfolio_snap(date);
            """)

    # ------------------------------------------------------------ #
    # 市场扫描
    # ------------------------------------------------------------ #

    def save_scan(self, market: str, results: list[dict]):
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            for r in results:
                conn.execute(
                    "INSERT INTO market_scans (scan_time,market,symbol,name,price,change_pct,market_cap,week_pct,month_pct,signal) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (now, market, r.get("symbol",""), r.get("name",""), r.get("price",0),
                     r.get("change_pct",0), r.get("mcap",0), r.get("week_pct",0),
                     r.get("month_pct",0), r.get("signal","")),
                )

    def query_scans(self, market: str = "", days: int = 7, symbol: str = "") -> list[dict]:
        q = "SELECT * FROM market_scans WHERE 1=1"
        params = []
        if market:
            q += " AND market=?"
            params.append(market)
        if symbol:
            q += " AND symbol=?"
            params.append(symbol)
        q += f" AND scan_time >= datetime('now', '-{days} days') ORDER BY scan_time DESC"

        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(q, params).fetchall()]

    # ------------------------------------------------------------ #
    # 宏观数据
    # ------------------------------------------------------------ #

    def save_macro(self, **kwargs):
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO macro_daily (timestamp,wti,brent,gold,silver,hsi,nasdaq,spy,dxy) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (now, kwargs.get("wti",0), kwargs.get("brent",0), kwargs.get("gold",0),
                 kwargs.get("silver",0), kwargs.get("hsi",0), kwargs.get("nasdaq",0),
                 kwargs.get("spy",0), kwargs.get("dxy",0)),
            )

    def query_macro(self, days: int = 30) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(
                f"SELECT * FROM macro_daily WHERE timestamp >= datetime('now', '-{days} days') ORDER BY timestamp",
            ).fetchall()]

    # ------------------------------------------------------------ #
    # IPO 报告
    # ------------------------------------------------------------ #

    def save_ipo_report(self, symbol: str, name: str, market: str, ipo_price: float,
                        current_price: float, report_text: str, rating: str = "",
                        ah_discount: float = 0, checklist_score: float = 0,
                        days_listed: int = 0):
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO ipo_reports (symbol,name,market,ipo_price,current_price,analyzed_at,"
                "report_text,rating,ah_discount,checklist_score,days_listed) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (symbol, name, market, ipo_price, current_price, now,
                 report_text, rating, ah_discount, checklist_score, days_listed),
            )

    def query_ipo_reports(self, symbol: str = "", days: int = 90) -> list[dict]:
        q = "SELECT * FROM ipo_reports WHERE 1=1"
        params = []
        if symbol:
            q += " AND symbol=?"
            params.append(symbol)
        q += f" AND analyzed_at >= datetime('now', '-{days} days') ORDER BY analyzed_at DESC"
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(q, params).fetchall()]

    # ------------------------------------------------------------ #
    # 持仓快照
    # ------------------------------------------------------------ #

    def save_portfolio_snapshot(self, total_value: float, total_pnl: float, positions: dict):
        today = datetime.utcnow().strftime("%Y-%m-%d")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO portfolio_snap (date,total_value,total_pnl,positions) VALUES (?,?,?,?)",
                (today, total_value, total_pnl, json.dumps(positions, ensure_ascii=False)),
            )

    def query_portfolio_history(self, days: int = 30) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(
                f"SELECT * FROM portfolio_snap WHERE date >= date('now', '-{days} days') ORDER BY date",
            ).fetchall()]

    # ------------------------------------------------------------ #
    # 告警历史
    # ------------------------------------------------------------ #

    def save_alert(self, symbol: str, rule_name: str, price: float, message: str):
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO alert_history (alert_time,symbol,rule_name,price,message) VALUES (?,?,?,?,?)",
                (now, symbol, rule_name, price, message),
            )

    # ------------------------------------------------------------ #
    # 统计
    # ------------------------------------------------------------ #

    def stats(self) -> dict:
        with self._conn() as conn:
            return {
                "scans": conn.execute("SELECT COUNT(*) FROM market_scans").fetchone()[0],
                "macro": conn.execute("SELECT COUNT(*) FROM macro_daily").fetchone()[0],
                "ipo_reports": conn.execute("SELECT COUNT(*) FROM ipo_reports").fetchone()[0],
                "snapshots": conn.execute("SELECT COUNT(*) FROM portfolio_snap").fetchone()[0],
                "alerts": conn.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0],
                "db_size_mb": round(Path(self.db_path).stat().st_size / 1e6, 2) if Path(self.db_path).exists() else 0,
            }


# 全局实例
db = DataStore()


# ------------------------------------------------------------------ #
# CLI
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "stats":
        s = db.stats()
        print(f"=== 数据库统计 ===")
        for k, v in s.items():
            print(f"  {k}: {v}")
    elif len(sys.argv) > 1 and sys.argv[1] == "macro":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 7
        for r in db.query_macro(days):
            print(f"  {r['timestamp'][:16]}  WTI=${r['wti']:.2f}  金=${r['gold']:.0f}")
    else:
        print("用法: datastore.py stats | macro [days]")
