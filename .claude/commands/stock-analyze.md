运行股票技术分析，读取已采集的历史数据，计算均线、RSI、波动率等指标并输出报告。

如果用户指定了标的代码（如 NVDA、2513.HK），只分析该标的。
否则分析所有跟踪标的。

执行命令：
```bash
python3 tools/stock_tracker/cli.py analyze $ARGUMENTS
```

将分析结果整理成表格展示给用户，重点标注超买/超卖信号。
