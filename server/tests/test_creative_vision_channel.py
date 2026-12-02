# -*- coding: utf-8 -*-
"""看图（多模态）通道回归测试 —— 纯离线，不联网、不烧额度。

【为什么必须有这个文件】
2026-09-16 真实故障：看图端点（/creative/inspire_image、/creative/img2story）把
image_url / data:base64 **拼进纯文本 prompt**，模型根本看不到图；几万字符的 base64
还会挤爆上下文 → 一律 503「在线模型未响应，请检查 ARK_API_KEY」，看图功能长期不可用，
且错误文案把排查方向带偏（以为是 key 问题）。

本文件用断言锁死三件事：
  1. 图片必须走结构化多模态消息（{"type": "image_url"}）——**禁止再退回拼文本**；
  2. 带图超时必须给出「去设置页配视觉模型」的可行动指引（而非笼统报错）；
  3. 视觉模型配置缺失时回退文本模型配置（不因缺配置直接崩）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from creative import llm as CLLM  # noqa: E402


def test_vision_parts_builds_structured_image_message():
    parts = CLLM._vision_parts("data:image/png;base64,AAAA", "看图说话")
    assert isinstance(parts, list) and len(parts) == 2, "应为 [文本, 图片] 两段"
    assert parts[0] == {"type": "text", "text": "看图说话"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,AAAA"


def test_vision_parts_without_text_still_has_image():
    parts = CLLM._vision_parts("https://example.com/a.png", "   ")
    assert len(parts) == 1 and parts[0]["type"] == "image_url", "空文本不应产生空文本段"


def test_chat_vision_json_sends_multimodal_payload(monkeypatch):
    """核心回归：出网 payload 的 messages[1].content 必须是数组且含 image_url。"""
    captured = {}

    def fake_post(url, payload, headers=None, timeout=None, tag="llm"):
        captured["payload"] = payload
        captured["timeout"] = timeout
        return True, {"choices": [{"message": {"content": '{"ok":1}'}}], "usage": {}}, ""

    monkeypatch.setattr(CLLM, "http_post_json", fake_post)
    monkeypatch.setattr(CLLM, "vision_llm",
                        lambda: ("vkey", "vmodel", "https://ark.example/api/v3"))

    out = CLLM.chat_vision_json("SYS", "看图", "data:image/png;base64,ZZZ")
    assert out == '{"ok":1}'
    content = captured["payload"]["messages"][1]["content"]
    assert isinstance(content, list), "图片被拼成文本了（回归！）"
    assert any(p.get("type") == "image_url" for p in content), "缺少结构化 image_url 段"
    assert captured["payload"]["model"] == "vmodel", "未使用视觉模型"
    assert captured["payload"]["response_format"] == {"type": "json_object"}


def test_chat_vision_json_uses_short_vision_timeout(monkeypatch):
    """不支持视觉的模型会一直挂着，超时必须短于文本默认值，避免用户干等。"""
    seen = {}

    def fake_post(url, payload, headers=None, timeout=None, tag="llm"):
        seen["timeout"] = timeout
        return True, {"choices": [{"message": {"content": "{}"}}], "usage": {}}, ""

    monkeypatch.setattr(CLLM, "http_post_json", fake_post)
    monkeypatch.setattr(CLLM, "vision_llm", lambda: ("k", "m", "https://ark.example/api/v3"))
    CLLM.chat_vision_json("S", "u", "data:image/png;base64,AA")
    assert seen["timeout"] == CLLM.VISION_TIMEOUT
    assert CLLM.VISION_TIMEOUT <= 180, "看图超时不应超过 180s"


def test_vision_llm_falls_back_to_text_config(monkeypatch):
    monkeypatch.setattr(CLLM, "online_llm",
                        lambda: ("k", "text-model", "https://ark.example/api/v3"))
    monkeypatch.setattr(CLLM, "_online_section", lambda: {})
    assert CLLM.vision_llm() == ("k", "text-model", "https://ark.example/api/v3")


def test_vision_llm_prefers_dedicated_vision_model(monkeypatch):
    monkeypatch.setattr(CLLM, "online_llm",
                        lambda: ("k", "text-model", "https://ark.example/api/v3"))
    monkeypatch.setattr(CLLM, "_online_section",
                        lambda: {"visionModel": "vis-model", "model": "text-model"})
    assert CLLM.vision_llm()[1] == "vis-model"


def test_fail_hint_mentions_vision_model_on_timeout(monkeypatch):
    """带图超时的提示必须可行动：点出模型名 + 指路「视觉模型」配置。"""
    import _creative_extras as CE

    monkeypatch.setattr(CLLM, "last_error",
                        lambda: "HTTPSConnectionPool(...): Read timed out. (read timeout=120)")
    monkeypatch.setattr(CLLM, "vision_model", lambda: "glm-5-2-260617")

    hint = CE._extras_fail_hint("看图灵感失败", image=True)
    assert "视觉模型" in hint, "未指路视觉模型配置：%s" % hint
    assert "超时" in hint, "未说明是超时：%s" % hint
    assert "glm-5-2-260617" in hint, "未点出当前模型名：%s" % hint


def test_fail_hint_plain_error_is_generic(monkeypatch):
    """非图片场景不误报视觉模型问题。"""
    import _creative_extras as CE

    monkeypatch.setattr(CLLM, "last_error", lambda: "调用失败（HTTP 401）：invalid api key")
    hint = CE._extras_fail_hint("灵感触发失败")
    assert "401" in hint
    assert "视觉模型" not in hint
