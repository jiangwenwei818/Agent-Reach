#!/usr/bin/env python3
"""KakaoTalk 告警配置助手 — 一步步引导完成 OAuth 授权。

运行: python3 setup_kakao.py

完成后会自动写入 alert_config.json，之后告警会推送到你的 KakaoTalk。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

CONFIG_PATH = Path(__file__).parent.parent / "data" / "alert_config.json"

GUIDE = """
╔══════════════════════════════════════════════════════════╗
║         🐯 Kospi Lens — KakaoTalk 告警配置               ║
╚══════════════════════════════════════════════════════════╝

准备工作（3 分钟）:

  1. 打开 https://developers.kakao.com/
  2. 登录你的 Kakao 账号
  3. 点击「내 애플리케이션」→「애플리케이션 추가하기」
  4. 应用名称填: Kospi Lens
  5. 创建后进入应用 → 「앱 키」页面 → 复制「REST API 키」

  6. 左侧菜单 →「카카오 로그인」→ 开启「활성화 설정」= ON
  7. 同页面 →「Redirect URI」→ 添加: https://localhost/callback
  8. 左侧菜单 →「동의항목」(Consent Items) → 找到「카카오톡 메시지 전송」→ 设为「선택 동의」

完成以上步骤后，把 REST API Key 粘贴到下面。
"""


def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def save_config(cfg: dict):
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def step1_get_api_key() -> str:
    print(GUIDE)
    api_key = input("请粘贴你的 REST API Key: ").strip()
    if not api_key or len(api_key) < 20:
        print("❌ API Key 格式不对，请重新复制")
        return step1_get_api_key()
    return api_key


def step2_authorize(api_key: str) -> str:
    auth_url = (
        f"https://kauth.kakao.com/oauth/authorize"
        f"?client_id={api_key}"
        f"&redirect_uri=https://localhost/callback"
        f"&response_type=code"
        f"&scope=talk_message"
    )

    print(f"\n正在打开浏览器进行 Kakao 授权...")
    print(f"如果浏览器没有自动打开，请手动访问:\n{auth_url}\n")
    webbrowser.open(auth_url)

    print("授权后浏览器会跳转到 https://localhost/callback?code=XXXXXX")
    print("页面会报错（正常的），从地址栏复制 code= 后面的值。\n")

    code = input("请粘贴 code 值: ").strip()
    if not code:
        print("❌ code 不能为空")
        return step2_authorize(api_key)
    return code


def step3_get_token(api_key: str, code: str) -> dict:
    url = "https://kauth.kakao.com/oauth/token"
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": api_key,
        "redirect_uri": "https://localhost/callback",
        "code": code,
    }).encode()

    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded",
    })

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except Exception as e:
        print(f"❌ 获取 token 失败: {e}")
        return {}


def step4_test_send(access_token: str) -> bool:
    """发一条测试消息到你自己的 KakaoTalk。"""
    url = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
    template = {
        "object_type": "text",
        "text": "🐯 小韩 Hanny · KakaoTalk 告警已接通！\n\n从现在起，韩股告警会推送到这里。\n• SK海力士 回踩入场信号\n• Naver 站稳确认信号\n• 三星电子 止损预警\n\n— Kospi Lens",
        "link": {
            "web_url": "https://kospilens.com",
            "mobile_web_url": "https://kospilens.com",
        },
        "button_title": "打开 Kospi Lens",
    }
    body = f"template_object={json.dumps(template, ensure_ascii=False)}".encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            return result.get("result_code") == 0
    except Exception as e:
        print(f"发送失败: {e}")
        return False


def main():
    # Step 1: REST API Key
    api_key = step1_get_api_key()

    # Step 2: OAuth 授权
    code = step2_authorize(api_key)

    # Step 3: 换取 token
    print("\n正在获取 access token...")
    token_data = step3_get_token(api_key, code)

    if not token_data.get("access_token"):
        print(f"❌ 授权失败: {token_data}")
        print("常见原因: code 过期（1 分钟有效），请重新运行脚本")
        return

    access_token = token_data["access_token"]
    refresh_token = token_data.get("refresh_token", "")
    print(f"✅ 获取 token 成功!")

    # Step 4: 测试发送
    print("\n发送测试消息到你的 KakaoTalk...")
    if step4_test_send(access_token):
        print("✅ KakaoTalk 测试消息已发送！去看看手机有没有收到。")
    else:
        print("⚠️  发送失败，但 token 已保存，可能是权限问题。")

    # Step 5: 写入配置
    cfg = load_config()
    cfg["kakao"] = {
        "rest_api_key": api_key,
        "access_token": access_token,
        "refresh_token": refresh_token,
    }
    save_config(cfg)
    print(f"\n✅ 配置已保存到 {CONFIG_PATH}")
    print("之后所有告警都会同时推送到: 飞书 + KakaoTalk + macOS 通知")

    # 提示 token 刷新
    expires_in = token_data.get("expires_in", 0)
    refresh_expires = token_data.get("refresh_token_expires_in", 0)
    print(f"\n📌 Token 有效期:")
    print(f"   access_token:  {expires_in // 3600}h (过期后用 refresh_token 自动续)")
    print(f"   refresh_token: {refresh_expires // 86400}d")
    print(f"   refresh_token 过期前需要重新运行此脚本")


if __name__ == "__main__":
    main()
