#!/usr/bin/env python3
"""跨市场套利分析 — HK ETF vs KRW 原股。

核心思路:
  * 交易时段不完全重叠: KR 09:00-15:30 KST, HK 09:30-16:00 HKT
  * KR 收盘后 (14:30 HKT), HK 仍交易 1.5h → HK 收盘价包含 KR 盘后信息 → 预测次日 KR 开盘
  * 若 ETF 是 1x 跟踪, 日收益率应接近 KR 原股 × fx 变化 → 偏离 = 溢价/折价
  * 若 ETF 是 2x 杠杆, beta≈2, 且长期有 beta decay

输出:
  - 跟踪误差 (HK 日收益率 - KR 日收益率, 20 日均值 + 标准差)
  - 隐含 beta (HK 累计收益 / KR 累计收益)
  - 最新一天的领先信号 (HK 收盘价隐含的次日 KR 预测)
"""

from __future__ import annotations

import argparse
import csv
import json
import urllib.request
from collections import defaultdict
from pathlib import Path

import fx as fx_mod

DATA_DIR = Path(__file__).parent / "data"
DAILY_CSV = DATA_DIR / "daily.csv"
KR_DAILY_CSV = DATA_DIR / "kr_daily.csv"

DEFAULT_PAIRS = [
    {"hk": "7709.HK", "kr": "000660", "name": "SK하이닉스", "leverage": 1.0},
    {"hk": "7747.HK", "kr": "005930", "name": "삼성전자",  "leverage": 1.0},
]


def _get_fx_krw_hkd() -> float:
    """拉 KRW→HKD 汇率。委托给 fx 模块 (带缓存 + 兜底)。"""
    return fx_mod.get_rate("KRW", "HKD")


def _load_closes(path: Path, symbol_col: str, symbol: str) -> dict[str, float]:
    """加载某标的的 date → close 映射，日期统一成 YYYY-MM-DD。"""
    result: dict[str, float] = {}
    if not path.exists():
        return result
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row[symbol_col] != symbol:
                continue
            d = row["date"]
            if len(d) == 8 and d.isdigit():
                d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            try:
                result[d] = float(row["close"])
            except (ValueError, TypeError):
                continue
    return result


def align_pair(hk_symbol: str, kr_symbol: str) -> list[dict]:
    """按日期对齐 HK/KR 收盘价序列, 返回共同交易日列表。"""
    hk = _load_closes(DAILY_CSV, "symbol", hk_symbol)
    kr = _load_closes(KR_DAILY_CSV, "code", kr_symbol)
    common = sorted(set(hk) & set(kr))
    return [{"date": d, "hk_close": hk[d], "kr_close": kr[d]} for d in common]


def compute_metrics(aligned: list[dict], fx: float, leverage: float = 1.0) -> dict:
    """在对齐的序列上计算跟踪误差、beta、溢价/折价。"""
    if len(aligned) < 2:
        return {"error": "数据不足 (<2 共同交易日)"}

    # 日收益率
    for i in range(1, len(aligned)):
        aligned[i]["hk_ret"] = (aligned[i]["hk_close"] - aligned[i - 1]["hk_close"]) / aligned[i - 1]["hk_close"]
        aligned[i]["kr_ret"] = (aligned[i]["kr_close"] - aligned[i - 1]["kr_close"]) / aligned[i - 1]["kr_close"]
        aligned[i]["tracking_err"] = aligned[i]["hk_ret"] - aligned[i]["kr_ret"] * leverage

    returns = aligned[1:]
    n = len(returns)

    hk_cum = aligned[-1]["hk_close"] / aligned[0]["hk_close"] - 1
    kr_cum = aligned[-1]["kr_close"] / aligned[0]["kr_close"] - 1
    implied_beta = hk_cum / kr_cum if kr_cum != 0 else None

    # 跟踪误差统计
    errs = [r["tracking_err"] for r in returns]
    mean_err = sum(errs) / n
    var_err = sum((e - mean_err) ** 2 for e in errs) / n
    std_err = var_err ** 0.5

    # 相关系数 (ρ)
    hk_rets = [r["hk_ret"] for r in returns]
    kr_rets = [r["kr_ret"] for r in returns]
    hk_mean = sum(hk_rets) / n
    kr_mean = sum(kr_rets) / n
    cov = sum((hk_rets[i] - hk_mean) * (kr_rets[i] - kr_mean) for i in range(n)) / n
    hk_std = (sum((x - hk_mean) ** 2 for x in hk_rets) / n) ** 0.5
    kr_std = (sum((x - kr_mean) ** 2 for x in kr_rets) / n) ** 0.5
    corr = cov / (hk_std * kr_std) if (hk_std > 0 and kr_std > 0) else None

    # 最新隐含溢价/折价: 把 HK 和 KR 同步基准化到起始日
    # ratio_today = hk_today / (kr_today * fx)
    # ratio_baseline = hk_first / (kr_first * fx)
    # premium = ratio_today / ratio_baseline - 1
    ratio_today = aligned[-1]["hk_close"] / (aligned[-1]["kr_close"] * fx)
    ratio_base = aligned[0]["hk_close"] / (aligned[0]["kr_close"] * fx)
    premium_since_base = ratio_today / ratio_base - 1

    # 最新一天的领先信号: HK 今日涨跌幅 - KR 今日涨跌幅
    latest = returns[-1]
    lead_signal = latest["hk_ret"] - latest["kr_ret"] * leverage

    return {
        "days": n,
        "start_date": aligned[0]["date"],
        "end_date": aligned[-1]["date"],
        "fx_krw_hkd": fx,
        "leverage_assumed": leverage,
        "hk_cum_return": hk_cum,
        "kr_cum_return": kr_cum,
        "implied_beta": implied_beta,
        "correlation": corr,
        "tracking_err_mean": mean_err,
        "tracking_err_std": std_err,
        "premium_vs_base": premium_since_base,
        "latest_date": latest["date"],
        "latest_hk_ret": latest["hk_ret"],
        "latest_kr_ret": latest["kr_ret"],
        "lead_signal": lead_signal,
        "recent": returns[-5:],
    }


def _fmt_pct(v: float | None, sign: bool = True) -> str:
    if v is None:
        return "--"
    return f"{v*100:+.2f}%" if sign else f"{v*100:.2f}%"


def analyze_pair(hk_symbol: str, kr_symbol: str, name: str, leverage: float, fx: float) -> None:
    print(f"\n{'='*60}")
    print(f"{name}  HK:{hk_symbol}  ↔  KR:{kr_symbol}  (假设杠杆 {leverage}x)")
    print(f"{'='*60}")

    aligned = align_pair(hk_symbol, kr_symbol)
    if not aligned:
        print("  ✗ 无共同交易日数据, 请先运行 cli.py fetch 和 fetch_kr.py")
        return

    m = compute_metrics(aligned, fx, leverage)
    if "error" in m:
        print(f"  ✗ {m['error']}")
        return

    print(f"  区间: {m['start_date']} → {m['end_date']}  ({m['days']} 个共同交易日)")
    hkd_usd = fx_mod.get_rate("HKD", "USD")
    krw_usd = fx_mod.get_rate("KRW", "USD")
    print(f"  汇率: KRW→HKD {fx:.6f}  |  HKD→USD {hkd_usd:.4f}  |  KRW→USD {krw_usd:.6f}")

    # 最新收盘价 (绝对价格 + USD 换算)
    hk_close = aligned[-1]["hk_close"]
    kr_close = aligned[-1]["kr_close"]
    hk_close_usd = hk_close * hkd_usd
    kr_close_usd = kr_close * krw_usd
    kr_close_hkd = kr_close * fx
    print(f"\n  最新收盘价 ({m['latest_date']}):")
    print(f"    HK ETF ({hk_symbol}):  HK${hk_close:,.2f}  "
          f"≈ US${hk_close_usd:,.2f}")
    print(f"    KR 原股 ({kr_symbol}): ₩{kr_close:,.0f}  "
          f"≈ HK${kr_close_hkd:,.2f} / US${kr_close_usd:,.2f}")
    # 经济等值: 1 股 KR 原股 (换成 HKD) 相当于多少股 HK ETF 的 HKD 金额
    # 注意: HK ETF 若是 2x 杠杆, 同等金额承担 2 倍日波动, 不等于同等风险敞口
    shares_equiv = kr_close_hkd / hk_close if hk_close > 0 else 0
    print(f"    经济等值: 1 股 KR 原股 ≈ {shares_equiv:.1f} 股 HK ETF "
          f"(仅金额等值, 杠杆 ETF 风险敞口不等)")

    print()
    print(f"  累计收益: HK {_fmt_pct(m['hk_cum_return'])}  |  KR {_fmt_pct(m['kr_cum_return'])}")
    if m["implied_beta"] is not None:
        tag = ""
        if abs(m["implied_beta"] - 1) < 0.15:
            tag = " → 确认 1x 跟踪"
        elif abs(m["implied_beta"] - 2) < 0.3:
            tag = " → 确认 2x 杠杆"
        else:
            tag = " → 非标准 beta, 注意"
        print(f"  隐含 beta: {m['implied_beta']:.2f}x{tag}")
    if m["correlation"] is not None:
        print(f"  日收益相关系数: {m['correlation']:.3f}")
    print(f"  跟踪误差 (日): 均值 {_fmt_pct(m['tracking_err_mean'])}  "
          f"标准差 {_fmt_pct(m['tracking_err_std'], sign=False)}")
    print(f"  区间累计溢价/折价: {_fmt_pct(m['premium_vs_base'])}  "
          f"(正=HK 更贵, 负=HK 更便宜)")

    print(f"\n  最新一天 ({m['latest_date']}):")
    print(f"    HK 涨跌: {_fmt_pct(m['latest_hk_ret'])}")
    print(f"    KR 涨跌: {_fmt_pct(m['latest_kr_ret'])}")
    print(f"    领先信号: HK - KR×{leverage} = {_fmt_pct(m['lead_signal'])}")

    zscore = m["lead_signal"] / m["tracking_err_std"] if m["tracking_err_std"] > 0 else 0
    print(f"    Z-score (vs 跟踪误差 σ): {zscore:+.2f}")
    if abs(zscore) >= 2:
        direction = "HK 领先 KR" if zscore > 0 else "HK 落后 KR"
        bias = "KR 次日可能补涨" if zscore > 0 else "KR 次日可能补跌"
        print(f"    ⚠️  强信号 ({direction}) — {bias}")
    elif abs(zscore) >= 1:
        print(f"    弱信号 — 关注次日 KR 开盘")
    else:
        print(f"    信号平稳")

    print(f"\n  近 5 日跟踪误差:")
    print(f"    {'date':<12} {'HK%':>8} {'KR%':>8} {'err%':>8}")
    for r in m["recent"]:
        print(f"    {r['date']:<12} {r['hk_ret']*100:>+7.2f}  "
              f"{r['kr_ret']*100:>+7.2f}  {r['tracking_err']*100:>+7.2f}")


def main():
    p = argparse.ArgumentParser(description="跨市场 ETF-原股套利分析")
    p.add_argument("--hk", help="HK ETF 代码 (如 7709.HK)")
    p.add_argument("--kr", help="KR 原股代码 (如 000660)")
    p.add_argument("--name", default="", help="显示名")
    p.add_argument("--leverage", type=float, default=1.0, help="假设 ETF 杠杆倍数")
    p.add_argument("--fx", type=float, default=None, help="KRW→HKD 汇率 (默认从 Yahoo 拉)")
    args = p.parse_args()

    fx = args.fx if args.fx is not None else _get_fx_krw_hkd()

    if args.hk and args.kr:
        analyze_pair(args.hk, args.kr, args.name or f"{args.hk}↔{args.kr}", args.leverage, fx)
    else:
        for pair in DEFAULT_PAIRS:
            analyze_pair(pair["hk"], pair["kr"], pair["name"], pair["leverage"], fx)


if __name__ == "__main__":
    main()
