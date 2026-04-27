# -*- coding: utf-8 -*-
"""Tavily — search + crawl + extract via mcporter MCP or API key."""

import os
import shutil
import subprocess
from .base import Channel


class TavilyChannel(Channel):
    name = "tavily"
    description = "全网搜索 + 深度爬取 + 结构化提取"
    backends = ["Tavily via mcporter"]
    tier = 0

    def can_handle(self, url: str) -> bool:
        return False  # Search/crawl channel, not URL-based

    def check(self, config=None):
        # Method 1: mcporter + Tavily MCP
        mcporter = shutil.which("mcporter")
        if mcporter:
            try:
                r = subprocess.run(
                    [mcporter, "config", "list"], capture_output=True,
                    encoding="utf-8", errors="replace", timeout=5,
                )
                if "tavily" in r.stdout.lower():
                    return "ok", "搜索 + 爬取 + 提取可用（via mcporter MCP）"
            except Exception:
                pass

        # Method 2: TAVILY_API_KEY env var
        if os.environ.get("TAVILY_API_KEY"):
            return "ok", "搜索 + 爬取 + 提取可用（via API Key）"

        return "off", (
            "需要 mcporter + Tavily MCP 或 TAVILY_API_KEY。安装：\n"
            "  方式一：mcporter config add tavily https://mcp.tavily.com/mcp\n"
            "  方式二：export TAVILY_API_KEY=tvly-xxx"
        )
