运行股票数据采集脚本，从 Yahoo Finance 拉取跟踪列表中所有标的的最新行情。

如果用户传入参数 `--init`，则拉取 3 个月历史数据进行初始化。
如果用户传入参数 `--range`，则按指定范围拉取（如 1mo, 6mo, 1y）。
否则默认拉取最近 5 天数据（增量采集，自动去重）。

执行命令：
```bash
python3 tools/stock_tracker/cli.py fetch $ARGUMENTS
```

将结果展示给用户。
