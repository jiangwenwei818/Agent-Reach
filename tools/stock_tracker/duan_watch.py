#!/usr/bin/env python3
"""段永平雪球动态监控 — 抓取@大道无形我有型最新发言，新内容推送飞书。

用法:
    python3 duan_watch.py             # 增量抓取，新发言推飞书
    python3 duan_watch.py --init      # 首次运行，记录所有 ID 但不推送
    python3 duan_watch.py --test      # 测试模式，强制推送最新一条
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import alert

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
SEEN_PATH = DATA_DIR / "duan_seen_ids.json"
COOKIE_PATH = DATA_DIR / "xueqiu_cookie.txt"  # 部署时直接放纯字符串

UID = 1247347556  # 大道无形我有型 (段永平)
NAME = "段永平"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# 关注关键词 — 命中即标记为 [重点]
KEYWORDS_HIGH = ["泡泡玛特", "POPMART", "POP MART", "LABUBU", "labubu", "MOLLY", "molly", "王宁", "潮玩"]
KEYWORDS_MID = ["茅台", "苹果", "网易", "拼多多", "腾讯", "段总", "保险公司", "卖put", "sell put"]


def _build_opener() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    cookie_str = ""
    if COOKIE_PATH.exists():
        cookie_str = COOKIE_PATH.read_text(encoding="utf-8").strip()
    if not cookie_str:
        try:
            sys.path.insert(0, str(Path(__file__).parent.parent.parent))
            from agent_reach.config import Config
            cfg = Config()
            cookie_str = cfg.get("xueqiu_cookie") or ""
        except Exception:
            pass
    if not cookie_str:
        raise RuntimeError(
            "未找到雪球 cookie。请将 cookie 字符串放入 "
            f"{COOKIE_PATH} 或 ~/.agent-reach/config.yaml (xueqiu_cookie 字段)"
        )
    for pair in cookie_str.split(";"):
        pair = pair.strip()
        if "=" not in pair:
            continue
        name, _, value = pair.partition("=")
        cookie = http.cookiejar.Cookie(
            version=0, name=name.strip(), value=value.strip(),
            port=None, port_specified=False,
            domain=".xueqiu.com", domain_specified=True, domain_initial_dot=True,
            path="/", path_specified=True,
            secure=True, expires=None, discard=True,
            comment=None, comment_url=None, rest={},
        )
        jar.set_cookie(cookie)
    return opener


def _clean(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    for entity, char in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")):
        text = text.replace(entity, char)
    return text.strip()


def _load_seen() -> set:
    if SEEN_PATH.exists():
        try:
            return set(json.loads(SEEN_PATH.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def _save_seen(seen: set):
    keep = sorted(seen)[-2000:]  # 只保留最近 2000 条 ID
    SEEN_PATH.write_text(json.dumps(keep), encoding="utf-8")


def fetch_latest(opener: urllib.request.OpenerDirector, pages: int = 2) -> list[dict]:
    posts = []
    for page in range(1, pages + 1):
        url = f"https://xueqiu.com/statuses/user_timeline.json?user_id={UID}&page={page}&count=20"
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://xueqiu.com/"})
        try:
            with opener.open(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            posts.extend(data.get("statuses", []))
        except Exception as e:
            print(f"[duan_watch] 第{page}页抓取失败: {e}")
            break
    return posts


def format_post(p: dict) -> str:
    dt = datetime.fromtimestamp(p["created_at"] / 1000).strftime("%m-%d %H:%M")
    text = _clean(p.get("description") or p.get("text") or "")
    likes = p.get("fav_count", 0)
    retweets = p.get("retweet_count", 0)
    pid = p["id"]

    # 标记类型
    is_high = any(kw in text for kw in KEYWORDS_HIGH)
    is_mid = any(kw in text for kw in KEYWORDS_MID)
    tag = "🔥重点" if is_high else ("⭐相关" if is_mid else "💬普通")

    return (
        f"{tag} {dt}  👍{likes} 🔁{retweets}\n"
        f"{text[:500]}\n"
        f"🔗 https://xueqiu.com/{UID}/{pid}"
    )


def main():
    parser = argparse.ArgumentParser(description="段永平雪球动态监控")
    parser.add_argument("--init", action="store_true", help="首次运行，标记所有为已读")
    parser.add_argument("--test", action="store_true", help="测试模式，强制推送最新一条")
    parser.add_argument("--quiet", action="store_true", help="不打印到 stdout")
    args = parser.parse_args()

    opener = _build_opener()
    posts = fetch_latest(opener, pages=2)
    if not posts:
        print("[duan_watch] 未抓到任何发言（cookie 可能过期）")
        return

    seen = _load_seen()
    new_posts = [p for p in posts if p["id"] not in seen]

    if args.init:
        for p in posts:
            seen.add(p["id"])
        _save_seen(seen)
        if not args.quiet:
            print(f"[duan_watch] 初始化：标记 {len(posts)} 条为已读")
        return

    if args.test:
        new_posts = posts[:1]
        if not args.quiet:
            print(f"[duan_watch] 测试模式：强制推送最新 1 条")

    if not new_posts:
        if not args.quiet:
            print(f"[duan_watch] 检查 {len(posts)} 条，无新发言")
        return

    # 按时间正序（旧→新）便于阅读
    new_posts.sort(key=lambda x: x["created_at"])

    if not args.quiet:
        print(f"[duan_watch] 发现 {len(new_posts)} 条新发言")

    # 分批推送（飞书消息大小限制）
    BATCH = 5
    for i in range(0, len(new_posts), BATCH):
        batch = new_posts[i:i + BATCH]
        body_parts = [format_post(p) for p in batch]
        body = "\n\n──────────\n\n".join(body_parts)
        title = f"📜 {NAME} 新动态 ({i+1}-{min(i+BATCH, len(new_posts))}/{len(new_posts)})"
        try:
            alert.send_alert(title, body)
        except Exception as e:
            print(f"[duan_watch] 飞书推送失败: {e}")
        if not args.quiet:
            print(f"  推送 batch {i//BATCH + 1}: {len(batch)} 条")

    # 标记已读
    if not args.test:
        for p in new_posts:
            seen.add(p["id"])
        _save_seen(seen)


if __name__ == "__main__":
    main()
