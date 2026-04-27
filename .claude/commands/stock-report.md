生成完整的股票跟踪报告。依次执行：

1. 先拉取最新数据：
```bash
python3 tools/stock_tracker/cli.py fetch
```

2. 再运行分析：
```bash
python3 tools/stock_tracker/cli.py analyze
```

将结果整理成一份简洁的市场概览报告，包含：
- 各标的当前价格和涨跌幅
- 超买/超卖信号提示
- 值得关注的异动

用表格形式呈现，方便用户快速浏览。
