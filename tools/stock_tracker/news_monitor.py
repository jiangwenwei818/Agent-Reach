#!/usr/bin/env python3
"""新闻监控 — 使用 Tavily API 检测关键事件并推送告警。

用法:
    python3 news_monitor.py                      检查所有关键词
    python3 news_monitor.py --hours 2            只看近2小时的新闻
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import alert

# ------------------------------------------------------------------ #
# 配置
# ------------------------------------------------------------------ #

SEEN_PATH = Path(__file__).parent / "data" / "seen_news.json"
CONFIG_PATH = Path(__file__).parent / "data" / "alert_config.json"

# 搜索查询组 — 针对不同主题
QUERY_GROUPS = {
    "🔴 美伊局势": [
        "Iran US ceasefire talks April 2026",
        "Hormuz strait status April 2026",
        "Trump Iran military action",
    ],
    "🛢 原油": [
        "WTI oil price breaking news",
        "crude oil ceasefire impact",
    ],
    "🇨🇳 智谱AI": [
        "Zhipu AI stock news 2026",
        "GLM-5 API pricing",
    ],
    "📊 港股AI": [
        "Hong Kong AI stocks MiniMax Zhipu",
    ],
}


def _load_config() -> dict:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _load_seen() -> set:
    if SEEN_PATH.exists():
        with open(SEEN_PATH, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def _save_seen(seen: set):
    recent = list(seen)[-300:]
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump(recent, f)


# ------------------------------------------------------------------ #
# Tavily API
# ------------------------------------------------------------------ #

def tavily_search(query: str, api_key: str, hours: int = 24) -> list[dict]:
    """使用 Tavily API 搜索新闻。"""
    url = "https://api.tavily.com/search"
    body = json.dumps({
        "api_key": api_key,
        "query": query,
        "search_depth": "basic",
        "time_range": "day" if hours <= 24 else "week",
        "max_results": 5,
        "include_answer": False,
    }).encode()

    req = urllib.request.Request(url, data=body,
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        return data.get("results", [])
    except Exception as e:
        print(f"  Tavily 错误: {e}")
        return []


# ------------------------------------------------------------------ #
# 主流程
# ------------------------------------------------------------------ #

def run(hours: int = 24):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"[{now}] 新闻监控 (Tavily API, 近{hours}小时)")

    cfg = _load_config()
    api_key = cfg.get("tavily_api_key", "")
    if not api_key:
        print("  ❌ 未配置 tavily_api_key")
        return

    seen = _load_seen()
    all_alerts = {}

    for group, queries in QUERY_GROUPS.items():
        group_results = []
        for q in queries:
            print(f"  搜索: {q}")
            results = tavily_search(q, api_key, hours)
            for r in results:
                title = r.get("title", "")
                url_link = r.get("url", "")
                news_id = url_link[:100]
                if news_id in seen or not title:
                    continue
                group_results.append({
                    "title": title,
                    "url": url_link,
                    "score": r.get("score", 0),
                    "content": r.get("content", "")[:200],
                })
                seen.add(news_id)

        if group_results:
            # 按相关性排序，取前3
            group_results.sort(key=lambda x: x["score"], reverse=True)
            all_alerts[group] = group_results[:3]

    _save_seen(seen)

    # 构建推送内容
    if all_alerts:
        lines = []
        total = 0
        for group, items in all_alerts.items():
            lines.append(f"\n**{group}**")
            for item in items:
                lines.append(f"• {item['title']}")
                total += 1

        if total > 0:
            title = f"📰 新闻监控 ({total}条新) — {now}"
            content = "\n".join(lines)
            print(f"\n  推送 {total} 条新闻到飞书")
            alert.send_alert(title, content)
        else:
            print("  无新增新闻")
    else:
        print("  无新增新闻")

    print("  完成\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=24, help="近N小时内")
    args = parser.parse_args()
    run(args.hours)


if __name__ == "__main__":
    main()
