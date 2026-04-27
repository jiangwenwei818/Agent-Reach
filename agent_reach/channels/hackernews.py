# -*- coding: utf-8 -*-
"""Hacker News — public API channel for stories, comments, users, and search.

Uses two official-adjacent APIs, no auth required:
  - Firebase API (hacker-news.firebaseio.com) for stories/items/users
  - Algolia HN Search (hn.algolia.com) for full-text search
"""

import json
import urllib.parse
import urllib.request
from typing import Any
from .base import Channel

_UA = "agent-reach/1.0"
_TIMEOUT = 10
_FIREBASE = "https://hacker-news.firebaseio.com/v0"
_ALGOLIA = "https://hn.algolia.com/api/v1"


def _get_json(url: str) -> Any:
    """Fetch *url* and return parsed JSON. Raises on HTTP/network errors."""
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _story_fields(item: dict) -> dict:
    """Normalize a Firebase 'story' item."""
    story_id = item.get("id", 0)
    return {
        "id": story_id,
        "title": item.get("title", ""),
        "url": item.get("url", f"https://news.ycombinator.com/item?id={story_id}"),
        "hn_url": f"https://news.ycombinator.com/item?id={story_id}",
        "score": item.get("score", 0),
        "by": item.get("by", ""),
        "descendants": item.get("descendants", 0),  # total comment count
        "time": item.get("time", 0),
        "type": item.get("type", ""),
        "text": item.get("text", "") or "",  # for Ask HN / Show HN
    }


class HackerNewsChannel(Channel):
    name = "hackernews"
    description = "Hacker News 热榜、帖子、评论与搜索"
    backends = ["HN Firebase API + Algolia Search (public)"]
    tier = 0

    # ------------------------------------------------------------------ #
    # URL routing
    # ------------------------------------------------------------------ #

    def can_handle(self, url: str) -> bool:
        from urllib.parse import urlparse
        d = urlparse(url).netloc.lower()
        return "news.ycombinator.com" in d or "ycombinator.com" in d

    # ------------------------------------------------------------------ #
    # Health check
    # ------------------------------------------------------------------ #

    def check(self, config=None):
        try:
            data = _get_json(f"{_FIREBASE}/topstories.json")
            if isinstance(data, list) and len(data) > 0:
                return "ok", "公开 API 可用（热榜、最新、精选、帖子详情、评论、搜索）"
            return "warn", "HN API 响应异常"
        except Exception as e:
            return "warn", f"HN API 连接失败（可能需要代理）：{e}"

    # ------------------------------------------------------------------ #
    # Story listings
    # ------------------------------------------------------------------ #

    def _fetch_ids(self, endpoint: str, limit: int) -> list:
        ids = _get_json(f"{_FIREBASE}/{endpoint}.json") or []
        ids = ids[:limit]
        results = []
        for sid in ids:
            try:
                item = _get_json(f"{_FIREBASE}/item/{sid}.json")
                if item:
                    results.append(_story_fields(item))
            except Exception:
                continue
        return results

    def get_top_stories(self, limit: int = 20) -> list:
        """获取热榜帖子（HN 首页）。

        Returns a list of dicts with keys:
          id, title, url, hn_url, score, by, descendants, time, type, text
        """
        return self._fetch_ids("topstories", limit)

    def get_new_stories(self, limit: int = 20) -> list:
        """获取最新帖子。"""
        return self._fetch_ids("newstories", limit)

    def get_best_stories(self, limit: int = 20) -> list:
        """获取高质量精选（评分最高）。"""
        return self._fetch_ids("beststories", limit)

    def get_ask_stories(self, limit: int = 20) -> list:
        """获取 Ask HN 帖子。"""
        return self._fetch_ids("askstories", limit)

    def get_show_stories(self, limit: int = 20) -> list:
        """获取 Show HN 帖子。"""
        return self._fetch_ids("showstories", limit)

    def get_job_stories(self, limit: int = 20) -> list:
        """获取 HN Jobs 帖子。"""
        return self._fetch_ids("jobstories", limit)

    # ------------------------------------------------------------------ #
    # Story detail with comments
    # ------------------------------------------------------------------ #

    def get_story(
        self,
        item_id: int,
        comment_depth: int = 2,
        top_n_comments: int = 20,
    ) -> dict:
        """获取帖子详情和评论树。

        Args:
            item_id:        帖子 ID
            comment_depth:  评论递归深度（默认 2，避免热门帖子请求爆炸）
            top_n_comments: 每层最多拉取的评论数（默认 20）

        Returns a dict with keys:
          id, title, url, hn_url, score, by, descendants, time, type, text,
          comments (list of dicts with: id, by, text, time, kids_count, replies)
        """
        item = _get_json(f"{_FIREBASE}/item/{item_id}.json")
        if not item:
            return {"error": f"item {item_id} not found"}

        story = _story_fields(item)
        kids = (item.get("kids") or [])[:top_n_comments]
        story["comments"] = [
            self._fetch_comment(kid, comment_depth, top_n_comments)
            for kid in kids
        ]
        return story

    def _fetch_comment(self, comment_id: int, depth: int, top_n: int) -> dict:
        """Recursively fetch a comment and its replies up to *depth*."""
        try:
            c = _get_json(f"{_FIREBASE}/item/{comment_id}.json")
        except Exception:
            return {"id": comment_id, "error": "fetch failed"}
        if not c or c.get("deleted") or c.get("dead"):
            return {"id": comment_id, "deleted": True}

        kids = c.get("kids") or []
        replies = []
        if depth > 1 and kids:
            replies = [self._fetch_comment(k, depth - 1, top_n) for k in kids[:top_n]]

        return {
            "id": c.get("id", comment_id),
            "by": c.get("by", ""),
            "text": c.get("text", "") or "",
            "time": c.get("time", 0),
            "kids_count": len(kids),
            "replies": replies,
        }

    # ------------------------------------------------------------------ #
    # User
    # ------------------------------------------------------------------ #

    def get_user(self, username: str) -> dict:
        """获取用户信息。

        Returns a dict with keys:
          id, created, karma, about, submitted_count
        """
        data = _get_json(f"{_FIREBASE}/user/{urllib.parse.quote(username)}.json")
        if not data:
            return {"error": f"user {username} not found"}
        submitted = data.get("submitted") or []
        return {
            "id": data.get("id", username),
            "created": data.get("created", 0),
            "karma": data.get("karma", 0),
            "about": data.get("about", "") or "",
            "submitted_count": len(submitted),
        }

    # ------------------------------------------------------------------ #
    # Live data (updates, maxitem)
    # ------------------------------------------------------------------ #

    def get_max_item_id(self) -> int:
        """当前最大的 item ID。从此往回遍历可穷举历史。"""
        return int(_get_json(f"{_FIREBASE}/maxitem.json") or 0)

    def get_updates(self, resolve_items: bool = False, limit: int = 50) -> dict:
        """获取最近变更的 item IDs 和 profile 名单（准实时）。

        用于增量轮询：每隔几分钟拉一次，可监控关键词新帖/新评论。

        Args:
            resolve_items: True 时把 item IDs 展开成完整字段（会多发 N 个请求）。
            limit:         resolve_items=True 时最多解析前 N 个 item。

        Returns a dict with keys:
          items (list of int or dict), profiles (list of str)
        """
        data = _get_json(f"{_FIREBASE}/updates.json") or {}
        items = data.get("items") or []
        profiles = data.get("profiles") or []

        if resolve_items:
            resolved = []
            for iid in items[:limit]:
                try:
                    item = _get_json(f"{_FIREBASE}/item/{iid}.json")
                    if item:
                        # updates 可能是 story / comment / job 任意类型
                        resolved.append(_story_fields(item) if item.get("type") in ("story", "job")
                                        else {
                                            "id": item.get("id", iid),
                                            "type": item.get("type", ""),
                                            "by": item.get("by", ""),
                                            "text": item.get("text", "") or "",
                                            "parent": item.get("parent", 0),
                                            "time": item.get("time", 0),
                                        })
                except Exception:
                    continue
            items = resolved

        return {"items": items, "profiles": profiles}

    # ------------------------------------------------------------------ #
    # Search (Algolia)
    # ------------------------------------------------------------------ #

    def search(
        self,
        query: str,
        limit: int = 20,
        sort: str = "popularity",
        tags: str = "story",
    ) -> list:
        """全文搜索（走 Algolia HN Search）。

        Args:
            query: 搜索关键词
            limit: 最多返回条数
            sort:  "popularity"（按评分）或 "date"（按时间）
            tags:  "story" / "comment" / "ask_hn" / "show_hn" / "poll"
                   多个用逗号：如 "story,show_hn"

        Returns a list of dicts with keys:
          id, title, url, hn_url, score, by, descendants, time, type
        """
        endpoint = "search" if sort == "popularity" else "search_by_date"
        params = urllib.parse.urlencode({
            "query": query,
            "tags": tags,
            "hitsPerPage": limit,
        })
        data = _get_json(f"{_ALGOLIA}/{endpoint}?{params}")
        hits = data.get("hits") or []
        results = []
        for h in hits:
            sid = h.get("objectID", "")
            results.append({
                "id": int(sid) if sid.isdigit() else sid,
                "title": h.get("title") or h.get("story_title") or "",
                "url": h.get("url") or f"https://news.ycombinator.com/item?id={sid}",
                "hn_url": f"https://news.ycombinator.com/item?id={sid}",
                "score": h.get("points", 0),
                "by": h.get("author", ""),
                "descendants": h.get("num_comments", 0),
                "time": h.get("created_at_i", 0),
                "type": ",".join(h.get("_tags", []) or []),
            })
        return results
