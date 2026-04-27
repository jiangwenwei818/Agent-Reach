#!/usr/bin/env python3
"""股票数据分析 — 读取 CSV 计算技术指标并输出报告。

数据源:
    --source stock   daily.csv (港股/美股, 默认)
    --source kr      kr_daily.csv (韩股 KRW 计价)
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"

SOURCES = {
    "stock": {
        "path": DATA_DIR / "daily.csv",
        "symbol_col": "symbol",
        "currency": "USD/HKD",
        "decimals": 2,
    },
    "kr": {
        "path": DATA_DIR / "kr_daily.csv",
        "symbol_col": "code",
        "currency": "KRW",
        "decimals": 0,
    },
}


def load_data(source: str = "stock") -> dict[str, list[dict]]:
    """按 symbol 分组加载数据，按日期排序。"""
    cfg = SOURCES[source]
    path = cfg["path"]
    sym_col = cfg["symbol_col"]

    if not path.exists():
        print(f"暂无数据 ({path})。请先运行 cli.py fetch / fetch_kr.py。")
        sys.exit(1)

    groups = defaultdict(list)
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            # 统一日期格式 YYYYMMDD → YYYY-MM-DD
            d = row["date"]
            if len(d) == 8 and d.isdigit():
                row["date"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            # 统一 symbol 列
            row["symbol"] = row[sym_col]
            row["close"] = float(row["close"]) if row["close"] else None
            row["high"] = float(row["high"]) if row["high"] else None
            row["low"] = float(row["low"]) if row["low"] else None
            row["volume"] = int(row["volume"]) if row["volume"] else 0
            row["change_pct"] = (
                float(row["change_pct"]) if row.get("change_pct") else None
            )
            groups[row["symbol"]].append(row)

    # 去重 + 排序 + 补算 change_pct (KR 源没有存)
    for sym in groups:
        seen = {r["date"]: r for r in groups[sym]}
        rows = sorted(seen.values(), key=lambda r: r["date"])
        for i, r in enumerate(rows):
            if r["change_pct"] is None and i > 0 and rows[i - 1]["close"]:
                prev = rows[i - 1]["close"]
                r["change_pct"] = round((r["close"] - prev) / prev * 100, 2)
        groups[sym] = rows

    return dict(groups)


def ma(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains.append(diff)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(diff))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def volatility(closes: list[float], period: int = 20) -> float | None:
    if len(closes) < period + 1:
        return None
    returns = []
    for i in range(-period, 0):
        if closes[i - 1] != 0:
            returns.append((closes[i] - closes[i - 1]) / closes[i - 1])
    if not returns:
        return None
    avg = sum(returns) / len(returns)
    var = sum((r - avg) ** 2 for r in returns) / len(returns)
    return round((var ** 0.5) * (252 ** 0.5) * 100, 1)


def _fmt_price(v: float | None, decimals: int) -> str:
    if v is None:
        return "--"
    if decimals == 0:
        return f"{v:,.0f}"
    return f"{v:,.{decimals}f}"


def analyze_one(symbol: str, rows: list[dict], source: str = "stock"):
    cfg = SOURCES[source]
    dec = cfg["decimals"]
    cur_sign = "₩" if source == "kr" else ""
    fp = lambda v: f"{cur_sign}{_fmt_price(v, dec)}"

    def _with_fx(krw: float) -> str:
        if source != "kr" or krw is None:
            return fp(krw)
        import fx as _fx  # 懒加载, 只在 kr 源时才拉汇率
        hkd = _fx.convert(krw, "KRW", "HKD")
        usd = _fx.convert(krw, "KRW", "USD")
        return f"{fp(krw)}  (≈ HK${hkd:,.2f} / US${usd:,.2f})"

    name = rows[-1]["name"]
    closes = [r["close"] for r in rows if r["close"] is not None]

    if len(closes) < 2:
        print(f"\n{'='*50}")
        print(f"{name} ({symbol}) — 数据不足（仅 {len(closes)} 天）")
        return

    cur = closes[-1]
    ma5 = ma(closes, 5)
    ma10 = ma(closes, 10)
    ma20 = ma(closes, 20)
    ma60 = ma(closes, 60)
    rsi_val = rsi(closes)
    vol = volatility(closes)

    chg_1d = rows[-1]["change_pct"]
    chg_5d = ((cur - closes[-6]) / closes[-6] * 100) if len(closes) >= 6 else None
    chg_20d = ((cur - closes[-21]) / closes[-21] * 100) if len(closes) >= 21 else None

    high_20 = max(closes[-20:]) if len(closes) >= 20 else max(closes)
    low_20 = min(closes[-20:]) if len(closes) >= 20 else min(closes)

    print(f"\n{'='*50}")
    print(f"{name} ({symbol})  [{cfg['currency']}]")
    print(f"{'='*50}")
    print(f"  现价:     {_with_fx(cur)}")
    if chg_1d is not None:
        print(f"  今日涨跌: {chg_1d:+.2f}%")
    if chg_5d is not None:
        print(f"  5日涨跌:  {chg_5d:+.2f}%")
    if chg_20d is not None:
        print(f"  20日涨跌: {chg_20d:+.2f}%")

    print(f"\n  均线:")
    for label, val in [("MA5", ma5), ("MA10", ma10), ("MA20", ma20), ("MA60", ma60)]:
        if val is None:
            continue
        pos = "上方" if cur > val else "下方"
        # MA20/60 是关键回踩/支撑位, 附带汇率换算
        price_str = _with_fx(val) if label in ("MA20", "MA60") else fp(val)
        print(f"    {label:<5}{price_str}  (股价在{pos}, 偏离 {(cur/val-1)*100:+.1f}%)")

    if rsi_val is not None:
        if rsi_val > 70:
            signal = "超买 ⚠️"
        elif rsi_val < 30:
            signal = "超卖 🟢"
        else:
            signal = "中性"
        print(f"\n  RSI(14): {rsi_val}  ({signal})")

    if vol is not None:
        risk = "高" if vol > 80 else ("中" if vol > 40 else "低")
        print(f"  年化波动率: {vol}%  (风险: {risk})")

    print(f"\n  近20日区间: {_with_fx(low_20)}")
    print(f"              — {_with_fx(high_20)}")
    if high_20 != low_20:
        position = (cur - low_20) / (high_20 - low_20) * 100
        print(f"  当前位置:   {position:.0f}% (0%=最低, 100%=最高)")

    print(f"\n  综合信号: ", end="")
    signals = []
    if ma5 and ma20 and ma60:
        if ma5 > ma20 > ma60:
            signals.append("多头排列 (MA5>20>60)")
        elif ma5 < ma20 < ma60:
            signals.append("空头排列 (MA5<20<60)")
        elif ma5 > ma20:
            signals.append("短期多头但中期未确认")
        else:
            signals.append("短期空头")
    elif ma5 and ma20:
        signals.append("短期均线在长期上方(多头)" if ma5 > ma20 else "短期均线在长期下方(空头)")
    if ma60 and cur < ma60:
        signals.append("⚠️ 跌破 MA60 (中期趋势线)")
    if rsi_val and rsi_val > 70:
        signals.append("RSI 超买，注意回调风险")
    elif rsi_val and rsi_val < 30:
        signals.append("RSI 超卖，可能有反弹机会")
    if vol and vol > 80:
        signals.append("波动率极高，控制仓位")

    print(" | ".join(signals) if signals else "数据不足，暂无信号")


def write_vault_note(symbol: str, rows: list[dict], source: str, vault: Path) -> Path:
    """写一份 YAML frontmatter 格式的分析笔记到 <vault>/03-Analysis/。"""
    cfg = SOURCES[source]
    dec = cfg["decimals"]
    closes = [r["close"] for r in rows if r["close"] is not None]
    if len(closes) < 2:
        return None

    cur = closes[-1]
    ma5 = ma(closes, 5)
    ma20 = ma(closes, 20)
    ma60 = ma(closes, 60)
    rsi_val = rsi(closes)
    vol = volatility(closes)
    chg_1d = rows[-1]["change_pct"]

    high_20 = max(closes[-20:]) if len(closes) >= 20 else max(closes)
    low_20 = min(closes[-20:]) if len(closes) >= 20 else min(closes)
    pos_pct = None
    if high_20 != low_20:
        pos_pct = round((cur - low_20) / (high_20 - low_20) * 100, 0)

    if ma5 and ma20 and ma60:
        if ma5 > ma20 > ma60:
            ma_trend = "bullish"
        elif ma5 < ma20 < ma60:
            ma_trend = "bearish"
        else:
            ma_trend = "mixed"
    else:
        ma_trend = "insufficient"

    if rsi_val is None:
        signal = "neutral"
    elif rsi_val > 70:
        signal = "overbought"
    elif rsi_val < 30:
        signal = "oversold"
    elif ma_trend == "bullish":
        signal = "bullish"
    elif ma_trend == "bearish":
        signal = "bearish"
    else:
        signal = "neutral"

    # 视觉映射
    signal_emoji = {
        "bullish": "🟢 多头", "bearish": "🔴 空头",
        "overbought": "🟠 超买", "oversold": "🟢 超卖",
        "neutral": "⚪ 中性",
    }
    callout_type = {
        "bullish": "bullish", "bearish": "bearish",
        "overbought": "risk", "oversold": "bullish",
        "neutral": "info",
    }.get(signal, "info")

    today = datetime.now().strftime("%Y-%m-%d")
    name = rows[-1].get("name", symbol)
    out_dir = vault / "03-Analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_sym = symbol.replace("/", "_").replace(".", "_")
    out_path = out_dir / f"{today}-{safe_sym}.md"

    def _f(v):
        return "null" if v is None else v

    price_fmt = f"{cur:.{dec}f}" if cur is not None else "null"
    chg_emoji = ""
    if chg_1d is not None:
        chg_emoji = "🟢" if chg_1d > 0 else ("🔴" if chg_1d < 0 else "⚪")

    def _row(label, value):
        return f"| {label} | {value} |"

    ma_rows = []
    for lbl, v in [("MA5", ma5), ("MA20", ma20), ("MA60", ma60)]:
        if v:
            pos = "⬆️" if cur > v else "⬇️"
            ma_rows.append(_row(lbl, f"{v:.{dec}f} {pos} ({(cur/v-1)*100:+.1f}%)"))
        else:
            ma_rows.append(_row(lbl, "--"))

    rsi_str = "--"
    if rsi_val is not None:
        rsi_icon = "🔥" if rsi_val > 70 else ("❄️" if rsi_val < 30 else "➖")
        rsi_str = f"{rsi_val} {rsi_icon}"

    vol_str = "--"
    if vol is not None:
        vol_icon = "🌋" if vol > 80 else ("⚡" if vol > 40 else "🌊")
        vol_str = f"{vol}% {vol_icon}"

    pos_str = f"{pos_pct:.0f}%" if pos_pct is not None else "--"
    chg_str = f"{chg_emoji} {chg_1d:+.2f}%" if chg_1d is not None else "--"

    lines = [
        "---",
        f"ticker: {symbol}",
        f"name: {name}",
        f"date: {today}",
        "type: technical-analysis",
        "source: stock-tracker",
        f"signal: {signal}",
        f"rsi: {_f(rsi_val)}",
        f"ma_trend: {ma_trend}",
        f"volatility: {_f(vol)}",
        f"position_pct: {_f(pos_pct)}",
        f"price: {price_fmt}",
        f"change_1d: {_f(chg_1d)}",
        f"currency: {cfg['currency']}",
        "tags: [analysis, technical]",
        "---",
        "",
        f"# {name} `{symbol}` — {today}",
        "",
        f"> [!{callout_type}] 主信号：{signal_emoji.get(signal, signal)}",
        f"> 均线态势：**{ma_trend}** · RSI：**{rsi_str}** · 20日位置：**{pos_str}**",
        "",
        f"🔗 [[01-Positions/{symbol}|查看持仓]]  ·  📝 [[06-Journal/{today}|今日日志]]",
        "",
        "## 📊 关键指标",
        "",
        "| 指标 | 数值 |",
        "|:---|---:|",
        _row("现价", f"**{price_fmt}** {cfg['currency']}"),
        _row("今日涨跌", chg_str),
        *ma_rows,
        _row("RSI(14)", rsi_str),
        _row("年化波动率", vol_str),
        _row("20日区间", f"{low_20:.{dec}f} — {high_20:.{dec}f}"),
        _row("当前位置", pos_str),
        "",
        "## 🎯 决策记录",
        "",
        "```yaml",
        "方向: ",
        "仓位动作: ",
        "入场价: ",
        "止损: ",
        "止盈: ",
        "重新评估时间: ",
        "```",
        "",
        "## 📝 笔记",
        "",
        "",
    ]

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def run(source: str = "stock", symbol: str | None = None, out_vault: str | None = None):
    data = load_data(source)
    total_records = sum(len(v) for v in data.values())
    print(f"数据源: {source} — {SOURCES[source]['path']}")
    print(f"已加载 {len(data)} 只标的, 共 {total_records} 条记录")

    vault_path = Path(out_vault).expanduser() if out_vault else None
    written = []

    if symbol:
        if symbol not in data:
            print(f"\n未找到 {symbol}，可用: {', '.join(sorted(data.keys()))}")
            sys.exit(1)
        analyze_one(symbol, data[symbol], source)
        if vault_path:
            p = write_vault_note(symbol, data[symbol], source, vault_path)
            if p:
                written.append(p)
    else:
        for sym, rows in sorted(data.items()):
            analyze_one(sym, rows, source)
            if vault_path:
                p = write_vault_note(sym, rows, source, vault_path)
                if p:
                    written.append(p)

        print(f"\n{'='*50}")
        print("提示: 数据越多分析越准确，建议每个交易日运行一次 fetch。")

    if vault_path and written:
        print(f"\n📝 已写入 vault: {vault_path}")
        print(f"   {len(written)} 个分析笔记 → 03-Analysis/")


def main():
    p = argparse.ArgumentParser(description="股票技术分析")
    p.add_argument("symbol", nargs="?", help="指定标的 (不填则分析全部)")
    p.add_argument("--source", choices=list(SOURCES.keys()), default="stock",
                   help="数据源: stock (港美股, 默认) / kr (韩股)")
    p.add_argument("--out-vault", help="Obsidian vault 路径，分析笔记将写入 <vault>/03-Analysis/")
    args = p.parse_args()
    run(args.source, args.symbol, args.out_vault)


if __name__ == "__main__":
    main()
