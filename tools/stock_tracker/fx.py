#!/usr/bin/env python3
"""股票工具 FX 模块 — 薄代理, 委托给 agent_reach.util.fx。

保留顶层 import 路径 `import fx` 的兼容性, 同时额外提供 `format_with_fx` 显示 helper。

用法:
    from fx import convert, get_rate, format_with_fx
    convert(1_136_000, "KRW", "HKD")   # ≈ 6020.8
"""

from __future__ import annotations

from agent_reach.util.fx import convert, get_rate, clear_cache  # noqa: F401


def format_with_fx(amount_krw: float) -> str:
    """KRW 金额格式化成 '₩X ≈ HK$Y / US$Z / ¥W' 一行。"""
    hkd = convert(amount_krw, "KRW", "HKD")
    usd = convert(amount_krw, "KRW", "USD")
    cny = convert(amount_krw, "KRW", "CNY")
    return f"₩{amount_krw:,.0f}  ≈ HK${hkd:,.2f} / US${usd:,.2f} / ¥{cny:,.2f}"


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 4:
        amt = float(sys.argv[1])
        print(convert(amt, sys.argv[2], sys.argv[3]))
    else:
        print("SK하이닉스 @ ₩1,136,000")
        print(f"  = HK${convert(1_136_000, 'KRW', 'HKD'):,.2f}")
        print(f"  = US${convert(1_136_000, 'KRW', 'USD'):,.2f}")
        print(f"  = ¥{convert(1_136_000, 'KRW', 'CNY'):,.2f}")
        print()
        print("汇率:")
        for pair in [("KRW", "HKD"), ("KRW", "USD"), ("HKD", "USD"), ("USD", "CNY")]:
            print(f"  {pair[0]}→{pair[1]}: {get_rate(*pair):.6f}")
