# -*- coding: utf-8 -*-
"""会话级模型覆盖回归（2026-09-10）。

背景：chat()/chat_stream() 曾写死 ark_model()（设置页模型），用户在工作台
下拉选了可用的 deepseek-v4-flash-260425，实际请求仍打到被限额暂停的
deepseek-v4-pro-ga → 429 SetLimitExceeded（"测试对话成功、创作就报错"）。
修复后：model 参数一路透传 start/refine → _run_loop → _run_chat_round →
chat/chat_stream，空值回退设置页模型。
"""
import json

import pytest

from creative import llm


@pytest.fixture
def fake_env(monkeypatch):
    monkeypatch.setattr(llm, "ark_key", lambda: "test-key")
    monkeypatch.setattr(llm, "ark_model", lambda: "default-pro-model")


def _fake_post_ok(captured):
    def fake_post(url, payload, headers=None, timeout=None, tag=None):
        captured["payload"] = payload
        return True, {"choices": [{"message": {"role": "assistant",
                                               "content": "hi"}}], "usage": {}}, ""
    return fake_post


def test_chat_uses_model_override(fake_env, monkeypatch):
    captured = {}
    monkeypatch.setattr(llm, "http_post_json", _fake_post_ok(captured))
    msg = llm.chat([{"role": "user", "content": "你好"}],
                   model="deepseek-v4-flash-260425")
    assert msg is not None
    assert captured["payload"]["model"] == "deepseek-v4-flash-260425"
    assert msg["model"] == "deepseek-v4-flash-260425"


def test_chat_blank_model_falls_back_to_settings(fake_env, monkeypatch):
    captured = {}
    monkeypatch.setattr(llm, "http_post_json", _fake_post_ok(captured))
    msg = llm.chat([{"role": "user", "content": "你好"}], model="  ")
    assert captured["payload"]["model"] == "default-pro-model"
    assert msg["model"] == "default-pro-model"


def test_chat_none_model_falls_back_to_settings(fake_env, monkeypatch):
    captured = {}
    monkeypatch.setattr(llm, "http_post_json", _fake_post_ok(captured))
    llm.chat([{"role": "user", "content": "你好"}], model=None)
    assert captured["payload"]["model"] == "default-pro-model"


def test_chat_stream_uses_model_override(fake_env, monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200
        text = ""

        def iter_lines(self):
            chunk = {"choices": [{"delta": {"content": "你"}}]}
            yield ("data: " + json.dumps(chunk, ensure_ascii=False)).encode("utf-8")
            yield b"data: [DONE]"

        def close(self):
            pass

    def fake_requests_post(url, headers=None, json=None, timeout=None,
                           stream=False):
        captured["payload"] = json
        return FakeResp()

    monkeypatch.setattr(llm.requests, "post", fake_requests_post)
    evs = list(llm.chat_stream([{"role": "user", "content": "你好"}],
                               model="deepseek-v4-flash-260425"))
    assert captured["payload"]["model"] == "deepseek-v4-flash-260425"
    assert captured["payload"]["stream"] is True
    assert any(e.get("type") == "delta" for e in evs)
    assert any(e.get("type") == "done" for e in evs)
