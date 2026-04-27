# 规则系统持续回测工作流 (2026-04-27 v1.0)

## 当前回测系统状态

### 已建立
- **rule_backtest.py** (Phase 1): 历史决策回验, 4/4 拦截率 100%
- **rule_engine.py** (Phase 2): 实时规则检查 + 自动 context
- **decision_log.py** (Phase 2): 决策 CRUD + 7d/30d PnL 跟踪
- **rule_cli.py** (Phase 2): CLI 5 命令 (check/record/log/review/scan)
- **weekly_review.py** (Phase 2.5): 决策分类 + 错过类型识别 + 改进优先级
- **data/decision_log.json**: 决策样本累积

### 当前样本 (4/27)
- 6 条决策记录
- 分类分布:
  - 🟢 规则保护型拒绝: 1 (智谱 870)
  - 🟢 规则执行成功: 1 (MiniMax 970 维持决策)
  - 🔴 心理回避型错过: 1 (中芯 4/15 不买)
  - 🔴 信息缺失型错过: 2 (AMD/INTC 没识别板块切换)
  - ⚪ 未分类: 1 (智谱 870 推荐, 用户避免)

## 持续回测节奏

### 日级 (每次 fetch 后, 自动)
```bash
# 跑 plan-execute scan
python3 tools/stock_tracker/rule_cli.py scan
```

输出: 哪些挂单接近触发 / 哪些已触发

### 周级 (周一/周五, 自动)
```bash
# 生成周报
python3 tools/stock_tracker/weekly_review.py

# 导出到 Obsidian
python3 -c "import sys; sys.path.insert(0, 'tools/stock_tracker'); from weekly_review import export_to_obsidian; print(export_to_obsidian())"
```

输出: 累积决策分类 + 改进优先级 + 累计错过成本

### 月级 (每月 28 日, 手动)
- 跑全月决策审视
- 评估规则有效性
- 调整阈值参数 (RSI / R:R / 仓位占比)
- 识别新规则 / 退休失效规则

## 决策日志录入规范

### 每次实际下单后
```bash
python3 tools/stock_tracker/rule_cli.py record SYMBOL PRICE ACTION QTY \
  --user-action EXECUTED \
  --verdict APPROVED|REJECT|MANUAL \
  --rationale "决策理由"
```

### 重要"未做的决策" (机会成本) 也要记录
```bash
python3 tools/stock_tracker/rule_cli.py record SYMBOL PRICE BUY QTY \
  --user-action SKIPPED \
  --verdict REJECT|未评估 \
  --rationale "为什么没买 + 错过 X% 涨幅"
```

## 关键指标跟踪

### 规则有效性指标
- **拦截率**: 错误决策被规则拒绝的比例 (目标 > 70%)
- **执行率**: 规则 BUY 后用户实际执行的比例 (目标 > 70%)
- **PnL alignment**: 规则建议方向与实际结果的相关性

### 学费/机会成本指标
- **信息缺失累计**: 因没看新闻/不知 catalyst 错过的金额
- **心理回避累计**: 因仓位/分批心理回避错过的金额
- **规则保护节省**: 规则拒绝避免的潜在亏损

### 规则升级指标
- 每月新增规则数
- 每月退休规则数
- 误判率变化趋势

## 当前优先升级项 (基于第一份周报)

### 🔧 优先级 1: 信息搜索强制化
- **现状**: 2 次信息缺失型错过 (DeepSeek V4, INTC 财报)
- **行动**:
  - Pre-Analysis Protocol v2 强制 Step 3 搜外部新闻
  - 建立 catalyst 日历 (财报/产品/合作)
  - 每日 fetch 后自动扫板块前 5 名涨幅
- **工具需求**:
  - yfinance.calendar 拉财报日历
  - news API 集成 (Tavily/Exa)
  - 板块涨跌排名脚本

### 🔧 优先级 2: 心理回避修正
- **现状**: 1 次心理回避 (中芯一手大)
- **行动**:
  - 港股仓位用占比, 不用心理感受
  - 建立"占比 vs 现金"自动计算
  - 不允许"X 一手太大"作为不行动理由
- **工具需求**:
  - portfolio.json 实时读取
  - 占比警示器 (< 30% 标"合理仓位")

### 🔧 优先级 3: 板块级思维强制化
- **现状**: 过度聚焦单只持仓, 忽视板块切换
- **行动**:
  - 每次 fetch 后扫板块涨跌
  - 识别"板块领涨切换"信号
  - 板块顶/底信号 (RSI ETF)
- **工具需求**:
  - SOXX/XLE 等板块 ETF RSI 监控
  - 同板块标的相对强弱排名

## Phase 3 触发条件

当满足以下任一条件, 启动 Phase 3 (规则动态调整):

- [ ] 累积决策样本 >= 20 条 (现在 6 条)
- [ ] 至少 1 条规则误判率 > 30%
- [ ] 用户主动请求"调整规则参数"
- [ ] 月度审视发现明显失效模式

## 失败模式监控

### 已识别的反复模式
1. **替代品陷阱** (4 次重复)
   - 4/9 智谱 → MiniMax 替代
   - 4/15 中芯 → 阿里替代
   - 4/16 腾讯/阿里 → 美团替代
   - 4/27 想买 AMD → 限价 $310 (没触发不算替代但相关)
2. **仓位无聊综合征** (3 次)
   - 4/16 美团事件
   - 4/24 想买 XE
   - 4/24 想买 AMD/INTC
3. **没看新闻就分析** (2 次)
   - 4/27 DeepSeek V4 漏看
   - 4/22-24 INTC 财报漏看

### 监控阈值
- 任一模式 12 月内 >= 5 次 → 升级为 hard rule
- 单次 monetary impact > $5K → 立即记录到 lesson memory

## 下一步行动

立即可做 (今天):
- [x] 录入 4 条历史决策样本
- [x] 跑第一份周报
- [x] 导出到 Obsidian

本周可做:
- [ ] 建立 catalyst 日历自动抓取
- [ ] 板块 RSI 监控脚本
- [ ] 仓位占比自动计算工具

下月可做:
- [ ] Phase 3 启动评估
- [ ] 规则参数微调 (基于累积样本)
- [ ] 集成到日常 fetch 工作流
