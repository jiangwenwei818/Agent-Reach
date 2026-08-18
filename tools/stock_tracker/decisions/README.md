# Decision Notes

这里放一种文档：**决策记录**。记的是**为什么这么定**和**放弃了什么** —— 代码、看板和记忆库都装不下的那部分。

结构借鉴 [deepseek-harness 的 Agent Notes](https://github.com/deepseek-ai/deepseek-harness/blob/master/.agents/notes/README.md)，但**去掉了所有需要多人协作才回本的机制**（中英双份、格式门禁脚本、归档哈希清单）。规则照搬，执法靠自觉。

## 与 memory 的分工

| | 放什么 | 谁读 |
|---|---|---|
| `~/.claude/.../memory/` | 教训、偏好、当前状态 —— **短、可召回** | 每次会话自动注入 |
| `decisions/` | 决策的完整理由、备选方案、代价 —— **长、可检索** | 需要时 grep |

memory 说"别再合理化了"；decision note 说"2026-05-13 我们考虑过 A/B/C，选了 B，因为……，代价是……"。

memory 条目可以用 `[[链接]]` 指向这里的笔记。

## 路径即元数据

```
{lifecycle}/{class}/yyyy-mm-dd-topic-title.md
```

两个维度全部编码在路径里，没有 frontmatter、没有索引文件。状态变化 = 移动文件。

### lifecycle（顶层目录）

- **`proposed/`** — 提出了但还没执行。
- **`implemented/`** — 已经在跑。**与现实保持同步**：规则改了阈值、脚本换了路径，在同一次改动里更新笔记里的事实。
- **`rejected/`** — 考虑过，否掉了。**只在它还能防住一个诱人的错误时保留**，否则删掉。

### class（二级目录）

| Class | 覆盖 |
|---|---|
| `strategy` | 什么时候买 / 卖 / 持有 —— 方向和时机 |
| `risk` | 亏损控制、仓位、对冲 —— **即使方向判断对了也适用** |
| `process` | 我和 Claude 怎么工作 —— 数据源优先级、校验流程、输出格式 |
| `tooling` | `stock_tracker` 代码本身的结构决策 |

`strategy` / `risk` 的分界：**赌哪个方向**是 strategy，**赌错了怎么办、赌对了下多少**是 risk。

## 文件格式

前三行固定：

```markdown
# Decision: <标题>

Status: <status>
```

`Status:` 三选一，且**必须与所在目录一致**：

- `Status: proposed`
- `Status: implemented`
- `Status: rejected — <一行说明为什么否>`

**只有 rejected 带内容** —— 读一篇被否的提案，你要的就是"为什么否"，它应该在第 3 行，不用往下翻。

状态行不写日期：文件名带的是**首次提出**的日期，其余交给 git。

### 正文骨架

一律以 `## Problem` 开场 —— 动机要能脱离方案单独成立。之后按 lifecycle 分：

```
proposed/     ## Problem → ## Proposal → …→ ## Alternatives considered → ## 验收标准 → ## 风险
implemented/  ## Problem → ## Decision  → …→ ## Alternatives considered → ## Consequences
rejected/     提案原样冻结，判决在 Status 行
```

`## Decision` 用**现在时**写已生效的现实。`implemented/` 里不该出现 `## Proposal` / `## 计划` / `## 验收标准` —— 那是提案腔。

中间的自定义章节（数据表、回测结果、触发条件）自由发挥。

### `## Alternatives considered` — 强制

每篇都要有。每个真实备选一段，说清它输在哪。

> 一个不记录"它打败了什么"的决策，是在邀请自己以后重新讨论一遍。

**备选方案只记录，不发明。** 如果当时的备选已不可考，写：

```markdown
<!-- alternatives-not-recorded -->
```

不要事后编一个出来充数。

## 什么时候写

任何**非平凡**的决策：改变交易规则、风控阈值、数据源、工作流程、输出格式，或任何以后可能想重新讨论的事。

更新已经拥有该决策的那篇笔记就算数，**不要建重复的**。

## 两条硬约束

**① 事实改，决策不改**

代码改了路径、规则调了阈值 → 在原文里改掉过时的事实，**不要追加变更历史**。

但决策本身反转 → **新写一篇 + 双向交叉链接**，不许把旧文件改成它的反面。

**② 写新笔记前先搜有没有旧的**

覆盖同一决策的旧笔记，要么明确标为被取代并交叉链接，要么就是你该更新的那一篇。部分取代不合并，两篇都留着并互链。

## 交叉引用

用相对 markdown 链接，形如：

```markdown
[双 LLM 审查](../../rejected/process/2026-05-12-dual-llm-review-for-distribution-calls.md)
```

不要写"见那篇关于 XX 的笔记"。链接在文件移动后可以机械检查，散文不行。

检查全部链接是否还有效：

```bash
python3 tools/stock_tracker/decisions/check_links.py
```
