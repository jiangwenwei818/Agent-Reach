使用 GLM-5V-Turbo 多模态 AI 分析股票截图或走势图。

支持的分析类型：
- `screenshot` — 分析财务/行情数据截图，提取关键指标
- `chart` — 分析 K 线走势图，判断趋势和形态
- `url` — 截取网页并分析
- `compare` — 对比多张截图

执行命令：
```bash
python3 tools/stock_tracker/cli.py vision $ARGUMENTS
```

如果用户没有指定图片路径，先帮用户截取相关页面的截图保存到 /tmp/ 目录，然后再调用 vision 分析。
