#!/usr/bin/env python3
"""检查 decisions/ 下所有笔记的相对链接是否有效，并校验 Status 行与所在目录一致。

用法: python3 tools/stock_tracker/decisions/check_links.py
"""

import re
import sys
from pathlib import Path

LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
FENCE = re.compile(r"^\s*```")
LIFECYCLES = {"proposed", "implemented", "rejected"}

root = Path(__file__).parent


def strip_fenced(text: str) -> str:
    """去掉围栏代码块 —— 里面的链接是示例，不该被检查。"""
    out, inside = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            inside = not inside
            continue
        if not inside:
            out.append(line)
    return "\n".join(out)


def main() -> int:
    bad_links, bad_status = [], []

    for md in sorted(root.rglob("*.md")):
        rel = md.relative_to(root)
        text = md.read_text(encoding="utf-8")

        for _, link in LINK.findall(strip_fenced(text)):
            if link.startswith(("http://", "https://", "#")):
                continue
            if not (md.parent / link).resolve().exists():
                bad_links.append(f"{rel} -> {link}")

        if rel.name == "README.md":
            continue

        # Status 行必须与 lifecycle 目录一致
        parts = rel.parts
        if len(parts) < 3 or parts[0] not in LIFECYCLES:
            bad_status.append(f"{rel}: 路径不是 {{lifecycle}}/{{class}}/<file>.md")
            continue
        m = re.search(r"^Status:\s*(\S+)", text, re.M)
        if not m:
            bad_status.append(f"{rel}: 缺少 Status 行")
        elif m.group(1) != parts[0]:
            bad_status.append(f"{rel}: Status 是 {m.group(1)}，但位于 {parts[0]}/")
        elif parts[0] == "rejected" and "—" not in text.split("Status:")[1].split("\n")[0]:
            bad_status.append(f"{rel}: rejected 必须在 Status 行给出理由（用 — 分隔）")

        if "## Alternatives considered" not in text and "<!-- alternatives-not-recorded -->" not in text:
            bad_status.append(f"{rel}: 缺少 ## Alternatives considered")

    for label, items in (("失效链接", bad_links), ("格式问题", bad_status)):
        print(f"=== {label} ===")
        print("\n".join(f"  {x}" for x in items) if items else "  无")

    return 1 if bad_links or bad_status else 0


if __name__ == "__main__":
    sys.exit(main())
