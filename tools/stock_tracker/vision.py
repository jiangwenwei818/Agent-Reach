#!/usr/bin/env python3
"""GLM-5V-Turbo 视觉分析模块 — 用 AI 看截图提取股票数据。"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
CONFIG_PATH = DATA_DIR / "vision_config.json"

API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
MODEL = "glm-5v-turbo"


def _load_api_key() -> str:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f).get("api_key", "")
    return os.environ.get("ZHIPU_API_KEY", "")


def save_api_key(key: str):
    config = {}
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            config = json.load(f)
    config["api_key"] = key
    fd = os.open(str(CONFIG_PATH), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def _call_vlm(prompt: str, image_path: str | None = None, image_url: str | None = None,
              video_url: str | None = None) -> str:
    """调用 GLM-5V-Turbo，支持本地图片、图片 URL 或视频 URL。"""
    api_key = _load_api_key()
    if not api_key:
        return "错误: 未配置 API Key，请运行: stock-tracker vision-key YOUR_KEY"

    content = []

    if video_url:
        content.append({"type": "video_url", "video_url": {"url": video_url}})
    elif image_path:
        with open(image_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        ext = Path(image_path).suffix.lstrip(".").lower()
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(ext, "image/png")
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    elif image_url:
        content.append({"type": "image_url", "image_url": {"url": image_url}})

    content.append({"type": "text", "text": prompt})

    payload = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
    }).encode()

    req = urllib.request.Request(API_URL, data=payload, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read())
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        return f"API 调用失败: {e}"


def analyze_screenshot(image_path: str) -> str:
    """分析股票/财务截图，提取关键数据。"""
    prompt = """请分析这张股票/财务数据截图，提取所有可见的关键信息。

请用以下格式输出：

## 基本信息
- 股票名称/代码
- 当前价格和涨跌幅

## 财务数据（如果可见）
- 营收、净利润、毛利率
- 市盈率、市净率、市销率
- 现金、负债

## 技术指标（如果可见）
- 均线、RSI、MACD 等

## 其他关键信息
- 分析师评级、目标价等

只输出截图中实际可见的数据，不要猜测。"""
    return _call_vlm(prompt, image_path=image_path)


def analyze_chart(image_path: str) -> str:
    """分析 K 线图/走势图，给出技术面判断。"""
    prompt = """请分析这张股票 K 线图或走势图：

1. 描述近期走势形态（上升/下降/震荡，是否有头肩顶、双底等典型形态）
2. 识别关键支撑位和阻力位
3. 判断当前趋势方向和强度
4. 给出短期（1-5天）的走势预判和依据

请基于图表中可见的数据做分析，不要编造数据。"""
    return _call_vlm(prompt, image_path=image_path)


# 港股代码 → 东方财富 URL（服务端渲染，headless 截图稳定）
# Yahoo Finance / 雪球 等 SPA 站点 headless 下无法渲染
EASTMONEY_HK_URL = "https://quote.eastmoney.com/hk/{code}.html"
EASTMONEY_US_URL = "https://quote.eastmoney.com/us/{symbol}.html"

# 股票代码 → 截图 URL 的自动路由
def _stock_url(symbol: str) -> str:
    """根据股票代码自动选择最佳截图数据源。"""
    if symbol.endswith(".HK"):
        code = symbol.replace(".HK", "").zfill(5)
        return EASTMONEY_HK_URL.format(code=code)
    # 美股
    return EASTMONEY_US_URL.format(symbol=symbol.upper())


def _take_screenshot(url: str, output_path: str) -> bool:
    """用 Chrome headless 截取网页，返回是否成功。"""
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    try:
        subprocess.run([
            chrome, "--headless=new", "--disable-gpu",
            f"--screenshot={output_path}",
            "--window-size=1440,900", "--hide-scrollbars",
            "--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            url,
        ], capture_output=True, timeout=30)
    except Exception:
        return False
    return Path(output_path).exists() and Path(output_path).stat().st_size > 10000


def analyze_url_page(url: str) -> str:
    """截取网页截图并分析内容。优先用东方财富等 SSR 站点。"""
    screenshot_path = str(DATA_DIR / "temp_screenshot.png")

    if not _take_screenshot(url, screenshot_path):
        return f"截图失败，请手动截图后使用: stock-tracker vision screenshot <图片路径>"

    return analyze_screenshot(screenshot_path)


def analyze_stock_page(symbol: str) -> str:
    """自动截取股票行情页面并分析（使用东方财富，稳定渲染）。"""
    url = _stock_url(symbol)
    screenshot_path = str(DATA_DIR / f"screenshot_{symbol.replace('.', '_')}.png")

    print(f"  截取 {url} ...", end=" ", flush=True)
    if not _take_screenshot(url, screenshot_path):
        return f"截图失败: {url}"
    print("OK")

    return analyze_screenshot(screenshot_path)


def analyze_stock_chart(symbol: str) -> str:
    """自动截取股票走势图并做技术分析（使用东方财富）。"""
    url = _stock_url(symbol)
    screenshot_path = str(DATA_DIR / f"chart_{symbol.replace('.', '_')}.png")

    print(f"  截取 {url} ...", end=" ", flush=True)
    if not _take_screenshot(url, screenshot_path):
        return f"截图失败: {url}"
    print("OK")

    return analyze_chart(screenshot_path)


def analyze_earnings_call(video_url: str) -> str:
    """分析财报发布会/业绩说明会视频，提取关键信息。"""
    prompt = """你是一位资深股票分析师。请分析这段公司财报发布会或业绩说明会视频，提取以下信息：

## 公司信息
- 公司名称、发言人身份

## 核心财务数据（视频中提到的）
- 营收、利润、增长率等关键数字

## 管理层态度
- 对业绩的评价是乐观还是谨慎？
- 对未来展望的关键措辞

## 战略方向
- 提到的新业务、新产品、新合作
- 投资重点和资源分配方向

## 风险信号
- 管理层回避或含糊的问题
- 提到的困难、挑战或不确定性

## 投资者关注点
- Q&A 环节的关键问题和回答（如有）

请基于视频中实际说的内容分析，标注信息来源的大致时间点。"""
    return _call_vlm(prompt, video_url=video_url)


def analyze_product_launch(video_url: str) -> str:
    """分析产品发布会视频，评估产品力和商业前景。"""
    prompt = """你是一位科技行业分析师。请分析这段产品发布会视频：

## 产品概述
- 发布了什么产品/技术
- 核心卖点和差异化

## 技术评估
- 展示了哪些技术能力
- 与竞品对比的 benchmark 数据（如果提到）
- 技术可行性判断

## 商业价值
- 目标用户群体
- 商业模式（收费/免费/API 计费）
- 潜在市场规模

## 对股价的潜在影响
- 短期：能否引发市场兴奋？
- 中期：能否转化为实际营收？
- 是否有过度承诺的迹象？

请基于视频中展示的实际内容分析。"""
    return _call_vlm(prompt, video_url=video_url)


def analyze_kol_opinion(video_url: str) -> str:
    """分析财经博主/KOL 的投资分析视频，提取核心观点。"""
    prompt = """请分析这段财经分析视频，提取核心内容：

## 分析标的
- 讨论的是哪只股票/哪个板块

## 核心观点
- 看多还是看空？
- 主要论据是什么（1-3 个）

## 关键数据
- 提到的具体价格、目标位、估值数据

## 风险提示
- 提到的风险因素

## 可信度评估
- 论据是否有数据支撑
- 是否存在明显的偏见或带货嫌疑
- 观点的独特性（是独立思考还是人云亦云）

用简洁的要点形式输出。"""
    return _call_vlm(prompt, video_url=video_url)


def analyze_video_general(video_url: str, custom_prompt: str | None = None) -> str:
    """通用视频分析，支持自定义提示词。"""
    prompt = custom_prompt or """请详细描述这段视频的内容：
1. 画面中有什么
2. 发生了什么事情
3. 关键时刻和重要信息
4. 视频的大致时长

请按时间顺序描述。"""
    return _call_vlm(prompt, video_url=video_url)


def compare_stocks(image_paths: list[str]) -> str:
    """对比多张股票截图。"""
    if len(image_paths) < 2:
        return "至少需要 2 张截图进行对比"

    prompt = """请对比分析这些股票截图：

1. 列出每只股票的关键指标
2. 用表格形式对比
3. 给出哪只更值得关注及原因

基于图中可见数据分析，不要编造。"""

    api_key = _load_api_key()
    if not api_key:
        return "错误: 未配置 API Key"

    content = [{"type": "text", "text": prompt}]
    for path in image_paths:
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

    payload = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
    }).encode()

    req = urllib.request.Request(API_URL, data=payload, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read())
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        return f"API 调用失败: {e}"
