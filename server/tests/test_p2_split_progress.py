# -*- coding: utf-8 -*-
"""P2 拆解分镜接入 ProgressEmitter 步骤级进度（设计文档 §4.1 / §4.2）。

机器判定要点：
① LLM 成功路径：解析故事→调用模型拆解→解析并归一化场次，3 步顺序推进并最终 done；
② LLM 不可用：函数不谎报失败，端点正则回退收尾（追加「正则回退拆分」步骤并 done）；
③ 步骤与 endpoints 调用契约一致（emitter.status 在 LLM 失败时仍为 running 由端点收尾）。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from progress import ProgressEmitter
import ai_local


@pytest.fixture(autouse=True)
def _isolate_model_settings(monkeypatch):
    """隔离数据库模型配置：测试的 local/online 路径不依赖 data/manju_app.db 的在线配置。

    data/manju_app.db 的 planning 已配置在线模型（豆包），若不清除，
    _resolve_llm_model_config 会把测试传入的 {"provider": "local"} 纠正为 online，
    绕过 ollama_available/ollama_chat 的 monkeypatch，误走真实在线调用。
    """
    monkeypatch.setattr(
        ai_local, "_get_llm_model_config",
        lambda purpose="create": {"provider": "local", "model": "llama3",
                                  "apiBase": "http://127.0.0.1:11434"},
    )


class _Collector:
    def __init__(self):
        self.events = []

    def __call__(self, channel, event, data):
        self.events.append((event, data))


def _make_emitter():
    return ProgressEmitter(
        "split-x", trace_id="t2", publish_fn=_Collector(),
        steps=["解析故事", "调用模型拆解", "解析并归一化场次", "正则回退拆分"],
        model="Ollama")


def _emit_names(em):
    return [ev[1].get("step_name") for ev in em._publish.events if ev[0] == "step"]


def test_split_llm_success_emits_three_steps(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps([
                            {"title": "第一场", "shots": [{"description": "晨跑"}]},
                            {"title": "第二场", "shots": [{"description": "对话"}]},
                        ]))
    em = _make_emitter()
    out = ai_local.split_story_with_llm("一个少年晨跑的故事", {"provider": "local", "model": "llama3"}, emitter=em)
    assert _emit_names(em) == ["解析故事", "调用模型拆解", "解析并归一化场次"]
    assert em.status == "done"
    assert len(out["segments"]) == 2


def test_split_llm_unavailable_keeps_emitter_running_for_regex_fallback(monkeypatch):
    # LLM 不可用：函数返回 None-segments，emitter 不 fail（交由端点正则回退收尾，诚实）
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: False)
    monkeypatch.setattr(ai_local, "ollama_list_models", lambda *a, **k: [])
    em = _make_emitter()
    out = ai_local.split_story_with_llm("故事", {"provider": "local", "model": "llama3"}, emitter=em)
    assert out["segments"] is None
    assert em.status == "running"  # 未 fail，等端点正则回退收尾
    assert _emit_names(em) == ["解析故事", "调用模型拆解"]


def test_split_online_provider_path(monkeypatch):
    captured = {}

    def _fake_online(prompt, mc, timeout=None, on_progress=None):
        captured["prompt"] = prompt
        return json.dumps([
            {"title": "场一", "shots": [{"description": "x"}]},
            {"title": "场二", "shots": [{"description": "y"}]},
        ]), {"provider": "openai"}

    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online)
    em = _make_emitter()
    out = ai_local.split_story_with_llm("故事", {"provider": "openai", "model": "gpt"}, emitter=em)
    assert em.status == "done"
    assert _emit_names(em)[-1] == "解析并归一化场次"
    assert len(out["segments"]) == 2


def test_split_emitter_none_keeps_backward_compat(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps([
                            {"title": "场一", "shots": [{"description": "a"}]},
                            {"title": "场二", "shots": [{"description": "b"}]},
                        ]))
    out = ai_local.split_story_with_llm("故事", {"provider": "local", "model": "x"})
    assert out["segments"] is not None
    assert len(out["segments"]) == 2


def test_split_progress_monotonic_on_success(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps([
                            {"title": "场一", "shots": [{"description": "a"}]},
                            {"title": "场二", "shots": [{"description": "b"}]},
                        ]))
    em = _make_emitter()
    ai_local.split_story_with_llm("故事", {"provider": "local", "model": "x"}, emitter=em)
    progs = [ev[1]["progress"] for ev in em._publish.events if ev[0] == "step"]
    assert progs == [0.25, 0.5, 0.75]
    assert em.progress == 1.0


def test_ollama_generate_stream_on_chunk(monkeypatch):
    """§4.2 流式生成：逐 chunk 回调累加文本，并正确拼接返回。"""
    import urllib.request as _ur

    class _FakeResp:
        def __init__(self, lines):
            self._lines = lines

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter(self._lines)

    lines = [
        b'{"response":"\xe4\xbd\xa0","done":false}\n',  # "你"
        b'{"response":"\xe5\xa5\xbd","done":true}\n',   # "好"
    ]
    monkeypatch.setattr(_ur, "urlopen", lambda req, timeout=None: _FakeResp(lines))

    got = []
    out = ai_local._ollama_generate_stream(
        "hi", model="m", base_url="http://127.0.0.1:11434", on_chunk=lambda d: got.append(d))
    assert out == "你好"
    assert got == ["你", "好"]


def test_ollama_generate_stream_no_cb_falls_back_to_nonstream(monkeypatch):
    """on_chunk 缺省 → 退化非流式（与 _ollama_generate 行为一致，向后兼容）。"""
    monkeypatch.setattr(ai_local, "_ollama_generate", lambda *a, **k: "plain")
    out = ai_local._ollama_generate_stream("hi", model="m", base_url=None, on_chunk=None)
    assert out == "plain"


def test_split_stream_emits_progress_log(monkeypatch):
    """§4.2 拆场流式期间：每累计≥80字发一条真实进度 log（机器判定）。"""

    def _fake_chat(prompt, **k):
        cb = k.get("on_chunk")
        if cb:
            cb("x" * 50)
            cb("y" * 50)  # 累计 100 字 → 触发进度 log
        return json.dumps([
            {"title": "第一场", "shots": [{"description": "晨跑"}]},
            {"title": "第二场", "shots": [{"description": "对话"}]},
        ])

    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat", _fake_chat)
    em = _make_emitter()
    out = ai_local.split_story_with_llm("一个少年晨跑的故事", {"provider": "local", "model": "llama3"}, emitter=em)
    assert out["segments"] is not None
    logs = [ev[1].get("log") or "" for ev in em._publish.events if ev[0] == "log"]
    assert any("模型生成中" in l for l in logs), logs


def test_online_call_heartbeat_and_no_timeout(monkeypatch):
    """在线模型无读超时（timeout=None）+ 等待期心跳 on_progress 被触发（机器判定）。"""
    import urllib.request as _ur
    import time as _time
    calls = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "结果"}}]}).encode("utf-8")

    def _fake_urlopen(req, timeout):
        calls["timeout"] = timeout
        _time.sleep(0.05)  # 阻塞 50ms，让间隔 10ms 的心跳线程至少触发一次
        return _FakeResp()

    monkeypatch.setattr(_ur, "urlopen", _fake_urlopen)
    monkeypatch.setattr(ai_local, "_ONLINE_LLM_HEARTBEAT_INTERVAL", 0.01)
    progress_calls = []
    raw, meta = ai_local._call_online_llm(
        "hi", {"apiBase": "http://x", "model": "m"},
        timeout=None, on_progress=lambda e: progress_calls.append(e))
    assert calls["timeout"] is None  # 必须等到模型响应，去除读超时
    assert raw == "结果"
    assert progress_calls, "等待期心跳应至少触发一次"


def test_split_online_emits_progress_logs(monkeypatch):
    """§4.2 在线拆镜：提交/等待心跳/返回 三类真实进度 log 均经 emitter 推送（机器判定）。"""
    captured = {}

    def _fake_online(prompt, mc, timeout=None, on_progress=None):
        captured["timeout"] = timeout
        captured["on_progress"] = on_progress
        if on_progress:
            on_progress(30)  # 模拟等待期心跳触发
        return json.dumps([
            {"title": "场一", "shots": [{"description": "x"}]},
            {"title": "场二", "shots": [{"description": "y"}]},
        ]), {"provider": "openai"}

    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online)
    em = _make_emitter()
    out = ai_local.split_story_with_llm("故事", {"provider": "openai", "model": "gpt"}, emitter=em)
    assert out["segments"] is not None
    assert captured["timeout"] is None
    assert captured["on_progress"] is not None  # split 已把心跳回调传给在线调用层
    logs = [ev[1].get("log") or "" for ev in em._publish.events if ev[0] == "log"]
    assert any("已连线在线模型" in l for l in logs), logs
    assert any("在线模型生成中" in l for l in logs), logs
    assert any("在线模型已返回" in l for l in logs), logs


def test_split_no_json_block_logs_raw_preview(monkeypatch):
    """拆镜失败（无 JSON 块）时留痕 raw_preview 日志，event=split_no_json_block（机器判定）。"""
    warnings = []

    class _FakeLogger:
        def warning(self, msg, *a, **k):
            warnings.append(msg)

        def info(self, *a, **k):
            pass

        def error(self, *a, **k):
            pass

        def exception(self, *a, **k):
            pass

    monkeypatch.setattr(ai_local, "logger", _FakeLogger())

    def _fake_online(prompt, mc, timeout=None, on_progress=None):
        # 模型返回非 JSON 内容（模拟截断 / 格式错乱）
        return "这是一段没有 JSON 的模型输出，模拟被截断的内容", {"provider": "openai", "model": "doubao-seed"}

    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online)
    em = _make_emitter()
    out = ai_local.split_story_with_llm("故事", {"provider": "openai", "model": "doubao-seed"}, emitter=em)
    assert out["segments"] is None
    assert out["meta"]["error"] == "无法从模型输出中解析 JSON 块"
    assert warnings, "失败分支应落 warning 日志"
    payload = json.loads(warnings[-1])
    assert payload["event"] == "split_no_json_block"
    assert payload["raw_preview"].startswith("这是一段没有 JSON")
    assert payload["raw_len"] > 0
