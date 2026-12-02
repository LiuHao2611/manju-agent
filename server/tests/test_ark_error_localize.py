# -*- coding: utf-8 -*-
"""回归：方舟平台错误（404 未开通 / 429 超限 / 401 key 错）必须中文化，
避免前端弹窗出现不透明的「未知错误」。

同时锁定：chat_stream 在非 200 时透出中文化 error（不发 SSE 文本）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import creative.llm as llm


def test_localize_404_notfound():
    body = ('{"error":{"code":"InvalidEndpointOrModel.NotFound",'
            '"message":"The model or endpoint X does not exist or you do not have access to it"}}')
    msg = llm._localize_ark_error(404, body, "doubao-seed-1-6")
    assert "未开通" in msg or "无访问权限" in msg
    assert "doubao-seed-1-6" in msg
    assert "未知错误" not in msg


def test_localize_429_setlimit():
    body = ('{"error":{"code":"SetLimitExceeded",'
            '"message":"Your account has reached the set inference limit"}}')
    msg = llm._localize_ark_error(429, body, "deepseek-v4-pro")
    assert "超限" in msg
    assert "deepseek-v4-pro" in msg
    assert "未知错误" not in msg


def test_localize_401_key():
    body = '{"error":{"code":"AuthenticationError","message":"Invalid token"}}'
    msg = llm._localize_ark_error(401, body)
    assert "API Key" in msg and ("无效" in msg or "未授权" in msg)
    assert "未知错误" not in msg


def test_localize_400_invalid_parameter():
    body = ('{"error":{"code":"InvalidParameter","message":"model not support"}}')
    msg = llm._localize_ark_error(400, body, "doubao-seedream-4-5")
    assert "拒绝" in msg
    assert "doubao-seedream-4-5" in msg
    assert "未知错误" not in msg


def test_localize_429_from_chat_stream(monkeypatch):
    """端到端：chat_stream 命中 429 时，yield 的 error 是中文化可行动提示。"""
    import types

    class _FakeResp:
        status_code = 429
        text = ('{"error":{"code":"SetLimitExceeded",'
                '"message":"Your account has reached the set inference limit"}}')

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_post(*a, **k):
        return _FakeResp()

    monkeypatch.setattr(llm, "requests", types.SimpleNamespace(post=_fake_post))
    monkeypatch.setattr(llm, "ark_key", lambda: "test-key")
    monkeypatch.setattr(llm, "ark_url", lambda: "https://ark.test/v3/chat/completions")

    evs = list(llm.chat_stream([{"role": "user", "content": "hi"}], model="deepseek-v4-pro"))
    assert evs and evs[0]["type"] == "error"
    assert "超限" in evs[0]["error"]
    assert "未知错误" not in evs[0]["error"]


def test_localize_404_from_chat_stream(monkeypatch):
    """端到端：chat_stream 命中 404 未开通时，error 提示去控制台开通。"""
    import types

    class _FakeResp:
        status_code = 404
        text = ('{"error":{"code":"InvalidEndpointOrModel.NotFound",'
                '"message":"does not exist or you do not have access to it"}}')

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_post(*a, **k):
        return _FakeResp()

    monkeypatch.setattr(llm, "requests", types.SimpleNamespace(post=_fake_post))
    monkeypatch.setattr(llm, "ark_key", lambda: "test-key")
    monkeypatch.setattr(llm, "ark_url", lambda: "https://ark.test/v3/chat/completions")

    evs = list(llm.chat_stream([{"role": "user", "content": "hi"}], model="doubao-x"))
    assert evs and evs[0]["type"] == "error"
    assert ("未开通" in evs[0]["error"]) or ("无访问权限" in evs[0]["error"])
    assert "未知错误" not in evs[0]["error"]
