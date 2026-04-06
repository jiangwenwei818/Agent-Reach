"""GLM-5V vision analysis — generates chart then calls vision model."""

import base64
import io
import os
import json
from pathlib import Path

from fetcher import load_symbol
from analyzer import closes, sma, bollinger


def _build_chart_base64(ticker: str) -> str | None:
    """Generate a simple price chart as PNG and return base64."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
        from datetime import datetime

        records = load_symbol(ticker)
        if not records:
            return None

        dates = [datetime.strptime(r["date"], "%Y-%m-%d") for r in records[-90:]]
        prices = closes(records)[-90:]
        ma20 = sma(prices, 20)
        ma50 = sma(prices, 50) if len(prices) >= 50 else [None] * len(prices)
        bb_up, _, bb_lo = bollinger(prices, 20)

        fig, ax = plt.subplots(figsize=(12, 6))
        ax.plot(dates, prices, label="Close", linewidth=1.5, color="#1f77b4")
        ax.plot(dates, [v for v in ma20], label="MA20", linestyle="--", color="orange", linewidth=1)
        ax.plot(dates, [v for v in ma50], label="MA50", linestyle="--", color="red", linewidth=1)
        ax.fill_between(dates, [v or prices[i] for i, v in enumerate(bb_up)],
                        [v or prices[i] for i, v in enumerate(bb_lo)],
                        alpha=0.1, color="gray", label="Bollinger")
        ax.set_title(f"{ticker} — 90-Day Chart", fontsize=14)
        ax.set_xlabel("Date")
        ax.set_ylabel("Price")
        ax.legend()
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        ax.xaxis.set_major_locator(mdates.WeekdayLocator(interval=2))
        plt.xticks(rotation=45)
        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=100)
        plt.close(fig)
        buf.seek(0)
        return base64.b64encode(buf.read()).decode()
    except ImportError:
        return None


def vision_analyze(ticker: str) -> dict:
    api_key = os.environ.get("GLM_API_KEY") or os.environ.get("ZHIPU_API_KEY")
    if not api_key:
        return {"ticker": ticker, "error": "GLM_API_KEY not set — skipping vision analysis"}

    chart_b64 = _build_chart_base64(ticker)
    if chart_b64 is None:
        return {"ticker": ticker, "error": "chart generation failed (matplotlib missing?)"}

    try:
        from zhipuai import ZhipuAI
        client = ZhipuAI(api_key=api_key)
        response = client.chat.completions.create(
            model="glm-4v",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{chart_b64}"}},
                    {"type": "text", "text": (
                        f"请分析 {ticker} 的K线图/价格走势图。"
                        "重点说明：1)当前趋势判断 2)支撑/阻力位 3)技术形态识别 4)短期操作建议。"
                        "请用中文回答，200字以内。"
                    )},
                ],
            }],
        )
        content = response.choices[0].message.content
        return {"ticker": ticker, "analysis": content}
    except ImportError:
        return {"ticker": ticker, "error": "zhipuai package not installed"}
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}
