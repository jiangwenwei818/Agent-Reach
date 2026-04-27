#!/usr/bin/env python3
"""韩股蜡烛图生成 — 纯 matplotlib, 无 mplfinance 依赖。

设计:
  * 亚洲惯例: 红涨绿跌
  * 上: 蜡烛图 + MA5/20/60 叠加
  * 下: 成交量柱 (红/绿跟随涨跌)
  * 数据源: KospiChannel (实时拉取, 任意时间框架)

用法:
    python chart.py 000660                          默认日 K 近 3 个月
    python chart.py 005930 --timeframe week         周 K 近 1 年
    python chart.py 000660 --start 20260101         自定义起始
    python chart.py --all                           watchlist 全批生成
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from agent_reach.channels import get_channel
from agent_reach.util.fx import get_rate

DATA_DIR = Path(__file__).parent / "data"
CHART_DIR = DATA_DIR / "candles"
CHART_DIR.mkdir(exist_ok=True)
WATCHLIST_PATH = DATA_DIR / "kr_watchlist.json"

# 亚洲惯例: 红涨绿跌
UP_COLOR = "#d93a3a"
DOWN_COLOR = "#2ca02c"
MA_COLORS = {5: "#ff9900", 10: "#9b59b6", 20: "#3498db", 60: "#e67e22"}

DEFAULT_RANGE = {
    "day": 90,      # 近 3 个月
    "week": 365,    # 近 1 年
    "month": 365 * 3,  # 近 3 年
}


def _setup_font():
    """让中韩字符正常显示 (macOS)。"""
    for fam in ["PingFang SC", "Heiti SC", "Apple SD Gothic Neo", "Arial Unicode MS"]:
        plt.rcParams["font.sans-serif"] = [fam] + plt.rcParams["font.sans-serif"]
    plt.rcParams["axes.unicode_minus"] = False


def _ma(values: list[float], period: int) -> list[float | None]:
    """滚动平均; 前 period-1 个位置填 None。"""
    out: list[float | None] = []
    for i in range(len(values)):
        if i + 1 < period:
            out.append(None)
        else:
            out.append(sum(values[i + 1 - period:i + 1]) / period)
    return out


def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y%m%d")


def draw(
    code: str,
    name: str,
    rows: list[dict],
    timeframe: str,
    save_path: Path,
) -> Path:
    """渲染蜡烛图 + 成交量柱。rows 需按日期升序。"""
    if not rows:
        raise ValueError("empty rows")

    dates = [_parse_date(r["date"]) for r in rows]
    opens = [r["open"] for r in rows]
    highs = [r["high"] for r in rows]
    lows = [r["low"] for r in rows]
    closes = [r["close"] for r in rows]
    volumes = [r["volume"] for r in rows]

    # 计算 MA
    ma_lines = {p: _ma(closes, p) for p in (5, 20, 60) if len(closes) >= p}

    fig, (ax_price, ax_vol) = plt.subplots(
        2, 1, figsize=(14, 8),
        gridspec_kw={"height_ratios": [3, 1]},
        sharex=True,
    )
    fig.patch.set_facecolor("#fafafa")

    # K 棒宽度 (天) — 日线 0.6, 周线 3, 月线 12
    width = {"day": 0.6, "week": 3.0, "month": 12.0}.get(timeframe, 0.6)

    for i, d in enumerate(dates):
        is_up = closes[i] >= opens[i]
        color = UP_COLOR if is_up else DOWN_COLOR
        body_low = min(opens[i], closes[i])
        body_high = max(opens[i], closes[i])
        # wick
        ax_price.vlines(d, lows[i], highs[i], color=color, linewidth=0.8, zorder=2)
        # body
        ax_price.add_patch(Rectangle(
            (mdates.date2num(d) - width / 2, body_low),
            width,
            max(body_high - body_low, 1),  # 十字星最小高度 1
            facecolor=color, edgecolor=color, zorder=3,
        ))

    # MA 线
    for period, values in ma_lines.items():
        ax_price.plot(
            dates, values,
            color=MA_COLORS.get(period, "gray"),
            linewidth=1.2, label=f"MA{period}",
            zorder=4,
        )

    # 成交量柱 (跟随涨跌染色)
    for i, d in enumerate(dates):
        is_up = closes[i] >= opens[i]
        ax_vol.bar(d, volumes[i], width=width,
                   color=UP_COLOR if is_up else DOWN_COLOR, alpha=0.6)

    # 最新价 + 均线位置标注
    latest_close = closes[-1]
    latest_open = opens[-1]
    chg_pct = (latest_close - opens[0]) / opens[0] * 100
    try:
        usd = latest_close * get_rate("KRW", "USD")
        hkd = latest_close * get_rate("KRW", "HKD")
        fx_str = f"  ≈ HK${hkd:,.0f} / US${usd:,.0f}"
    except Exception:
        fx_str = ""

    label = {"day": "日 K", "week": "周 K", "month": "月 K"}.get(timeframe, timeframe)
    title = (f"{name} ({code})  {label}  |  "
             f"区间: {rows[0]['date']} → {rows[-1]['date']}  |  "
             f"区间涨跌: {chg_pct:+.1f}%")
    ax_price.set_title(title, fontsize=13, pad=10)

    # 最新价水平线
    ax_price.axhline(latest_close, color="#555", linewidth=0.5, linestyle="--", alpha=0.5)
    ax_price.annotate(
        f"  ₩{latest_close:,}{fx_str}",
        xy=(dates[-1], latest_close),
        xytext=(5, 0), textcoords="offset points",
        fontsize=9, color="#333",
        va="center",
    )

    ax_price.set_ylabel("Price (KRW)")
    ax_price.grid(True, alpha=0.3, linestyle="--")
    ax_price.legend(loc="upper left", fontsize=9, framealpha=0.9)
    ax_price.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"{x:,.0f}"))

    ax_vol.set_ylabel("Volume")
    ax_vol.grid(True, alpha=0.3, linestyle="--")
    ax_vol.yaxis.set_major_formatter(plt.FuncFormatter(
        lambda x, _: f"{x/1e6:.1f}M" if x >= 1e6 else f"{x/1e3:.0f}K"
    ))

    # X 轴日期格式
    if timeframe == "day":
        ax_vol.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
        ax_vol.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    else:
        ax_vol.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
        ax_vol.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))

    plt.setp(ax_vol.xaxis.get_majorticklabels(), rotation=30, ha="right")
    plt.tight_layout()
    plt.savefig(save_path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return save_path


def plot_stock(code: str, timeframe: str, start: str | None, end: str | None) -> Path:
    ch = get_channel("kospi")
    name = ch.get_realtime(code).get("name", code)

    if start is None:
        days_back = DEFAULT_RANGE.get(timeframe, 90)
        start = datetime.now().strftime("%Y%m%d")
        start = (datetime.now().replace() - __import__("datetime").timedelta(days=days_back)).strftime("%Y%m%d")
    if end is None:
        end = datetime.now().strftime("%Y%m%d")

    rows = ch.get_history(code, timeframe, start, end)
    if not rows:
        raise RuntimeError(f"{code}: no history data")

    out_path = CHART_DIR / f"{code}_{timeframe}_{start}_{end}.png"
    return draw(code, name, rows, timeframe, out_path)


def load_watchlist() -> dict:
    if WATCHLIST_PATH.exists():
        return json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    return {}


def main():
    p = argparse.ArgumentParser(description="韩股蜡烛图生成 (matplotlib)")
    p.add_argument("code", nargs="?", help="韩股代码 (如 000660)")
    p.add_argument("--all", action="store_true", help="跑 watchlist 全部标的")
    p.add_argument("--timeframe", choices=["day", "week", "month"], default="day")
    p.add_argument("--start", default=None, help="起始日 YYYYMMDD (默认按时间框架)")
    p.add_argument("--end", default=None, help="结束日 YYYYMMDD (默认今天)")
    args = p.parse_args()

    _setup_font()

    if args.all:
        wl = load_watchlist()
        codes = list(wl.keys())
    elif args.code:
        codes = [args.code]
    else:
        p.error("需要 code 或 --all")

    for code in codes:
        try:
            path = plot_stock(code, args.timeframe, args.start, args.end)
            print(f"✓ {code} → {path}")
        except Exception as e:
            print(f"✗ {code}: {e}")


if __name__ == "__main__":
    main()
