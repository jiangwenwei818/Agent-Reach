---
description: 对一只即将/刚上市的新股进行深度研究，生成完整报告（公司概况/AH折价/同行对比/打新Checklist/暗盘策略/R:R分析/评级）
user-invocable: true
---

对以下新股进行深度 IPO 研究: $ARGUMENTS

## 执行步骤

1. **解析输入**: 从用户描述中提取股票代码、公司名称、招股价、A 股对标、赛道、每手股数
2. **运行 ipo_research.py**: 
   ```bash
   .venv/bin/python tools/stock_tracker/ipo_research.py {代码} \
     --name "{名称}" --ipo-price {招股价} \
     --a-share {A股代码} --sector "{赛道}" \
     --lot-size {每手} --peers {同行列表}
   ```
3. **补充分析**: 
   - 搜索公司官网/最新新闻
   - 对比今日上市的其他新股表现
   - 调用 GLM-5V 信息增强版分析（如果有图表）
4. **结合记忆框架判断**:
   - feedback_ipo_strategy: 8 项 Checklist
   - feedback_oil_bellwether: 原油当天方向（决定买入日）
   - feedback_30_70_entry: 波动率分档 + 限价策略
   - feedback_backtest_insights: R:R > 2:1 门槛
5. **给出明确结论**: 打/不打/暗盘买不买/入场价位/止损止盈

## 如果信息不足
主动搜索补充:
- 公司官网 (WebFetch)
- 招股书关键数据 (WebFetch aastocks/etnet)
- A 股财务数据 (Yahoo Finance)
- 同行对比数据 (datasource.py)

## 输出格式
完整报告 + 一句话结论 + 操作建议（挂单价/止损/目标）
