# -*- coding: utf-8 -*-
"""创意工坊·LLM 中文乱码回归测试。

根因（2026-09-10）：chat_stream 用 resp.iter_lines(decode_unicode=True)，
按 resp.encoding 解码；Ark 的 SSE 响应（text/event-stream）不带 charset，
requests 默认 resp.encoding=ISO-8859-1，中文 UTF-8 字节被误解码成 mojibake
（"è¢«å¬..."），入库后前端全乱。

本测试 mock 出「ISO-8859-1 默认编码 + UTF-8 bytes 流」的真实 Ark 行为，
断言修复后内容能正确还原为中文（而非 mojibake）。
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import pytest


def _fake_resp_sse():
    class FakeResp:
        status_code = 200
        encoding = "iso-8859-1"  # 模拟 Ark SSE 无 charset 时的默认误判

        def iter_lines(self):
            # 用 bytes 模拟「原始 UTF-8 流」（iter_lines 不带 decode_unicode）
            yield b'data: {"choices":[{"delta":{"content":"\xe8\xa2\xab\xe5\x82\xac\xe7\xa8\xbf"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{"content":"\xe7\x9a\x84\xe4\xb8\xad\xe6\x96\x87"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{"reasoning_content":"\xe6\x80\x9d\xe8\x80\x83"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{}}],"usage":{"completion_tokens":5}}\n\n'
            yield b'data: [DONE]\n\n'

    return FakeResp()


def _fake_resp_json():
    class FakeResp:
        status_code = 200
        encoding = "iso-8859-1"

        @property
        def content(self):
            return b'{"choices":[{"message":{"content":"\xe4\xb8\xad\xe6\x96\x87\xe6\xb5\x8b\xe8\xaf\x95"}}],"usage":{}}'

        @property
        def text(self):
            return self.content.decode("utf-8")

    return FakeResp()


@pytest.fixture
def patch_llm(monkeypatch):
    import creative.llm as L
    monkeypatch.setattr(L, "ark_key", lambda: "test-key")
    monkeypatch.setattr(L, "ark_url", lambda: "http://test")
    return L


def test_chat_stream_utf8_no_mojibake(patch_llm, monkeypatch):
    """流式 chat：中文必须正确还原，不能是 mojibake。"""
    L = patch_llm

    def fake_post(*a, **k):
        return _fake_resp_sse()

    monkeypatch.setattr(L.requests, "post", fake_post)
    events = list(L.chat_stream([{"role": "user", "content": "hi"}]))
    done = [e for e in events if e.get("type") == "done"]
    assert done, "应收到 done 事件"
    content = done[0]["message"]["content"]
    # 正确中文
    assert content == "被催稿的中文", "流式内容被误解码成 mojibake: %r" % content
    # 确认不是 mojibake 形态（不应含 latin-1 误码特征字符）
    assert "è¢«" not in content, "仍是 mojibake: %r" % content
    # reasoning 也应正确
    reasoning = done[0]["message"].get("reasoning", "")
    assert reasoning == "思考", "reasoning 被误解码: %r" % reasoning


def test_http_post_json_utf8(patch_llm, monkeypatch):
    """非流式 http_post_json：content 必须正确还原为中文。"""
    L = patch_llm

    def fake_post(*a, **k):
        return _fake_resp_json()

    monkeypatch.setattr(L.requests, "post", fake_post)
    ok, data, err = L.http_post_json(
        "http://test", {"model": "m", "messages": []}, headers={})
    assert ok, "http_post_json 应成功: %s" % err
    assert data["choices"][0]["message"]["content"] == "中文测试", \
        "非流式内容被误解码: %r" % data["choices"][0]["message"]["content"]
