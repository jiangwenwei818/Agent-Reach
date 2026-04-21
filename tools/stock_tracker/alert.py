#!/usr/bin/env python3
"""股票告警模块 — 支持飞书webhook、Telegram Bot、KakaoTalk Channel、通用webhook、邮件、macOS通知。"""

from __future__ import annotations

import json
import smtplib
import urllib.request
from email.mime.text import MIMEText
from pathlib import Path

CONFIG_PATH = Path(__file__).parent / "data" / "alert_config.json"


def _load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _get_feishu_token(app_id: str, app_secret: str) -> str | None:
    """获取飞书 tenant_access_token。"""
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    body = json.dumps({"app_id": app_id, "app_secret": app_secret}).encode()
    req = urllib.request.Request(url, data=body,
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        return data.get("tenant_access_token")
    except Exception as e:
        print(f"[告警] 飞书获取token失败: {e}")
        return None


def _colorize_for_feishu(text: str) -> str:
    """自动给涨跌数据染色 (飞书 markdown)。红涨绿跌 (亚洲惯例)。"""
    import re
    # +X.XX% → 红色
    text = re.sub(r'(\+\d+[\d,.]*%)', r"<font color='red'>\1</font>", text)
    # -X.XX% → 绿色
    text = re.sub(r'(-\d+[\d,.]*%)', r"<font color='green'>\1</font>", text)
    # ₩ 价格数字加粗
    text = re.sub(r'(₩[\d,]+)', r'**\1**', text)
    text = re.sub(r'(\$[\d,.]+)', r'**\1**', text)
    return text


def send_feishu(title: str, content: str):
    """飞书开放平台App发消息（支持webhook和app两种模式）。"""
    cfg = _load_config()

    # 模式1: 简单webhook
    webhook_url = cfg.get("feishu_webhook")
    if webhook_url:
        colored = _colorize_for_feishu(content)
        body = json.dumps({
            "msg_type": "interactive",
            "card": {
                "header": {"title": {"tag": "plain_text", "content": title}},
                "elements": [{"tag": "markdown", "content": colored}],
            },
        }).encode()
        req = urllib.request.Request(webhook_url, data=body,
                                    headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status == 200
        except Exception as e:
            print(f"[告警] 飞书webhook发送失败: {e}")
            return False

    # 模式2: 飞书开放平台App (app_id + app_secret + chat_id)
    feishu = cfg.get("feishu", {})
    app_id = feishu.get("app_id")
    app_secret = feishu.get("app_secret")
    chat_id = feishu.get("chat_id")

    if not all([app_id, app_secret, chat_id]):
        print("[告警] 未配置飞书，跳过")
        return False

    token = _get_feishu_token(app_id, app_secret)
    if not token:
        return False

    url = "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id"
    msg_body = json.dumps({
        "receive_id": chat_id,
        "msg_type": "interactive",
        "content": json.dumps({
            "type": "template",
            "data": {
                "template_id": "",
                "template_variable": {},
            },
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": title}},
            "elements": [{"tag": "markdown", "content": content}],
        }),
    }).encode()

    req = urllib.request.Request(url, data=msg_body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            if result.get("code") == 0:
                print("[告警] 飞书发送成功")
                return True
            else:
                # 降级为纯文本消息
                return _send_feishu_text(token, chat_id, f"{title}\n\n{content}")
    except Exception as e:
        print(f"[告警] 飞书发送失败: {e}")
        return _send_feishu_text(token, chat_id, f"{title}\n\n{content}")


def _send_feishu_text(token: str, chat_id: str, text: str) -> bool:
    """飞书纯文本消息（降级方案）。"""
    url = "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id"
    body = json.dumps({
        "receive_id": chat_id,
        "msg_type": "text",
        "content": json.dumps({"text": text}),
    }).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            ok = result.get("code") == 0
            if ok:
                print("[告警] 飞书文本消息发送成功")
            else:
                print(f"[告警] 飞书发送失败: {result}")
            return ok
    except Exception as e:
        print(f"[告警] 飞书文本发送失败: {e}")
        return False


def send_telegram(title: str, content: str) -> bool:
    """Telegram Bot 推送 — 支持 Markdown 格式 + 涨跌颜色 emoji。

    配置 alert_config.json:
      "telegram": {"bot_token": "123456:ABC...", "chat_id": "-100123456789"}

    获取方式:
      1. 找 @BotFather 创建 bot → 得到 bot_token
      2. 把 bot 拉进群/频道 → 发条消息 → 访问
         https://api.telegram.org/bot<TOKEN>/getUpdates 找到 chat_id
    """
    cfg = _load_config()
    tg = cfg.get("telegram", {})
    token = tg.get("bot_token")
    chat_id = tg.get("chat_id")
    if not token or not chat_id:
        return False

    # Telegram MarkdownV2: 涨跌用 emoji 标记（TG 不支持颜色但支持 bold/emoji）
    import re
    text = f"*{title}*\n\n{content}"
    # +X.XX% → 🔴 bold
    text = re.sub(r'(\+\d+[\d,.]*%)', r'🔴 *\1*', text)
    # -X.XX% → 🟢 bold
    text = re.sub(r'(-\d+[\d,.]*%)', r'🟢 *\1*', text)
    # MarkdownV2 需要转义特殊字符
    escape_chars = r'_[]()~`>#+-=|{}.!'
    def escape_md(t):
        for c in escape_chars:
            t = t.replace(c, f'\\{c}')
        return t
    # 先保护 bold markers, 再转义其他
    parts = text.split('*')
    for i in range(len(parts)):
        if i % 2 == 0:  # 非 bold 部分需要转义
            parts[i] = escape_md(parts[i])
    text = '*'.join(parts)

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "MarkdownV2",
    }).encode()
    req = urllib.request.Request(url, data=body,
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            ok = result.get("ok", False)
            if ok:
                print("[告警] Telegram 发送成功")
            else:
                print(f"[告警] Telegram 发送失败: {result}")
            return ok
    except Exception as e:
        print(f"[告警] Telegram 发送失败: {e}")
        return False


def send_kakao(title: str, content: str) -> bool:
    """KakaoTalk Channel 推送 — 通过 Kakao 알림톡 / 비즈 메시지 API。

    配置 alert_config.json:
      "kakao": {
        "rest_api_key": "YOUR_KAKAO_REST_API_KEY",
        "redirect_uri": "https://localhost",
        "access_token": "USER_ACCESS_TOKEN"
      }

    首次获取 access_token 流程:
      1. Kakao Developers 创建应用 → 拿到 REST API Key
      2. 浏览器访问: https://kauth.kakao.com/oauth/authorize?client_id=<KEY>&redirect_uri=https://localhost&response_type=code&scope=talk_message
      3. 授权后拿到 code → 换取 access_token
      4. 填入 alert_config.json
    """
    cfg = _load_config()
    kakao = cfg.get("kakao", {})
    access_token = kakao.get("access_token")
    if not access_token:
        return False

    # 尝试发送, 401 时自动 refresh token
    ok = _kakao_send(access_token, title, content)
    if ok:
        return True

    # refresh token 续期
    refreshed = _kakao_refresh_token(kakao)
    if refreshed:
        return _kakao_send(refreshed, title, content)
    return False


def _kakao_refresh_token(kakao: dict) -> str | None:
    """用 refresh_token 换新 access_token 并保存。"""
    refresh = kakao.get("refresh_token")
    api_key = kakao.get("rest_api_key")
    if not refresh or not api_key:
        return None
    url = "https://kauth.kakao.com/oauth/token"
    import urllib.parse
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "client_id": api_key,
        "refresh_token": refresh,
    }).encode()
    try:
        req = urllib.request.Request(url, data=body,
                                    headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        new_token = data.get("access_token")
        if new_token:
            cfg = _load_config()
            cfg["kakao"]["access_token"] = new_token
            if data.get("refresh_token"):
                cfg["kakao"]["refresh_token"] = data["refresh_token"]
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            print("[告警] KakaoTalk token 已自动刷新")
            return new_token
    except Exception as e:
        print(f"[告警] KakaoTalk refresh 失败: {e}")
    return None


def _kakao_send(access_token: str, title: str, content: str) -> bool:
    """KakaoTalk 나에게 보내기 实际发送。"""
    # KakaoTalk 나에게 보내기 (发给自己) API
    url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
    template = {
        "object_type": "text",
        "text": f"🐯 {title}\n\n{content}",
        "link": {"web_url": "https://kospilens.com", "mobile_web_url": "https://kospilens.com"},
        "button_title": "查看详情",
    }
    body = f"template_object={json.dumps(template, ensure_ascii=False)}".encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            ok = result.get("result_code") == 0
            if ok:
                print("[告警] KakaoTalk 发送成功")
            return ok
    except urllib.request.HTTPError as e:
        if e.code == 401:
            return False  # 让上层 refresh 后重试
        print(f"[告警] KakaoTalk 发送失败: HTTP {e.code}")
        return False
    except Exception as e:
        print(f"[告警] KakaoTalk 发送失败: {e}")
        return False


def send_webhook(title: str, content: str):
    """通用 webhook (Discord/Slack/自定义)。"""
    cfg = _load_config()
    url = cfg.get("webhook_url")
    if not url:
        return False

    body = json.dumps({"text": f"**{title}**\n{content}"}).encode()
    req = urllib.request.Request(url, data=body,
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"[告警] webhook 发送失败: {e}")
        return False


def send_email(title: str, content: str):
    """通过 SMTP 发送邮件。"""
    cfg = _load_config()
    smtp = cfg.get("smtp", {})
    if not smtp.get("host"):
        return False

    msg = MIMEText(content, "plain", "utf-8")
    msg["Subject"] = title
    msg["From"] = smtp["from"]
    msg["To"] = smtp["to"]

    try:
        with smtplib.SMTP_SSL(smtp["host"], smtp.get("port", 465)) as s:
            s.login(smtp["user"], smtp["password"])
            s.send_message(msg)
        return True
    except Exception as e:
        print(f"[告警] 邮件发送失败: {e}")
        return False


def send_macos_notification(title: str, content: str) -> bool:
    """macOS 原生通知 — 零配置，开箱即用。"""
    import subprocess
    # 截断过长内容（macOS 通知有长度限制）
    short = content[:200].replace('"', '\\"').replace('\n', ' ')
    script = f'display notification "{short}" with title "{title}" sound name "Glass"'
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
        return True
    except Exception:
        return False


def send_alert(title: str, content: str):
    """尝试所有配置的渠道发送告警。优先级: 飞书 → Telegram → KakaoTalk → webhook → 邮件 → macOS 通知。"""
    sent = False
    if send_feishu(title, content):
        sent = True
    if send_telegram(title, content):
        sent = True
    if send_kakao(title, content):
        sent = True
    if send_webhook(title, content):
        sent = True
    if send_email(title, content):
        sent = True
    # macOS 通知作为兜底 — 即使没配任何渠道也能收到
    send_macos_notification(title, content)
    if not sent:
        print(f"[告警] {title}")
        print(content)
    return sent
