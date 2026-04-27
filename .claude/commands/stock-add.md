添加一只新的股票到跟踪列表。

用户需要提供股票代码和中文名称，格式：SYMBOL 名称
例如：AAPL 苹果、9888.HK 百度、TSLA 特斯拉

执行命令：
```bash
python3 tools/stock_tracker/cli.py add $ARGUMENTS
```

添加成功后，自动运行 fetch 拉取该标的的历史数据：
```bash
python3 tools/stock_tracker/cli.py fetch
```
