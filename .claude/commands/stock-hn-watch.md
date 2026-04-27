监控 Hacker News 上与跟踪列表相关的新讨论，用于捕捉技术社区对 AI/半导体/能源等标的的早期信号。

参数：关键词（可选，逗号分隔。不填则自动从 watchlist.json 生成）

## 执行流程

### Step 1: 确定关键词集合

如果 `$ARGUMENTS` 为空，从 watchlist 自动生成：
```python
import json
from pathlib import Path

wl = json.loads(Path("tools/stock_tracker/data/watchlist.json").read_text())
# 英文代码 + 中文/英文公司名都作为关键词（小写）
keywords = set()
for code, name in wl.items():
    keywords.add(code.lower())
    keywords.add(name.lower())
# 额外关键词
keywords.update(["ai chip", "inference", "llm", "datacenter", "nuclear smr"])
```

否则直接用 `$ARGUMENTS`（逗号分隔）拆成 keywords。

### Step 2: 拉取 HN 实时变更

```python
from agent_reach.channels.hackernews import HackerNewsChannel
hn = HackerNewsChannel()

# 同时拉热榜 + updates 准实时变更
top = hn.get_top_stories(limit=50)
new = hn.get_new_stories(limit=50)
updates = hn.get_updates(resolve_items=True, limit=50)["items"]

# 按 ID 去重
seen = {}
for pool in (top, new, updates):
    for item in pool:
        seen[item["id"]] = item
all_items = list(seen.values())
```

### Step 3: 关键词匹配

对每个 item，在 `title` + `text` 里做不区分大小写的子串匹配：
```python
hits = []
for item in all_items:
    blob = (item.get("title","") + " " + item.get("text","")).lower()
    matched = [k for k in keywords if k in blob]
    if matched:
        hits.append({**item, "matched": matched})
```

### Step 4: 补拉评论（仅命中项）

对每条命中的 story，拉前 10 条顶层评论了解社区观点：
```python
for h in hits:
    if h.get("type") == "story":
        detail = hn.get_story(h["id"], comment_depth=1, top_n_comments=10)
        h["comments"] = detail.get("comments", [])
```

### Step 5: 去重与持久化

读取 `tools/stock_tracker/data/hn_seen_ids.json`（不存在则空集），过滤掉已推送过的 ID，保留新的。处理完后把所有命中 ID 追加写回。

### Step 6: 输出报告

按关键词分组，每组列出：
- 标题 + HN 链接 + 外链
- 分数 / 评论数 / 作者
- 前 3 条高票评论摘要（每条 ≤ 80 字）
- 命中关键词标签

```
=== HN 监控报告 [时间] ===
命中 N 条新讨论，覆盖 M 个标的

## OKLO / 核电
[523pt 187c] Small modular reactors reach commercial tipping point
  https://news.ycombinator.com/item?id=...
  原文：https://...
  Top 评论:
    - user1: SMR 成本仍比天然气高 40%...
    - user2: OKLO 的 Aurora 方案最激进...
  命中: oklo, nuclear smr

## NVDA / 英伟达
...
```

## 重要原则

1. **只关心增量** — 用 `hn_seen_ids.json` 严格去重，不重复推送
2. **不做情绪判断** — 直接呈现原文和评论，由用户自己判断信号
3. **HN 社区偏技术** — 对"XX 公司发新产品"类纯营销帖不敏感，对"XX 架构有问题"类深度帖反应强
4. **配合 `/loop` 使用** — `/loop 30m /stock-hn-watch` 可以做半小时级别监控
5. **非股价信号** — HN 讨论是"早期技术圈关注度"，领先股价但不等于股价，需结合 stock-analyze 判断
