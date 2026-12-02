# -*- coding: utf-8 -*-
"""提示词反推·流式生成器单测（mock chat_stream，不烧额度）。

验证 reverse_two_stage_stream 产出事件序列：
  stage_start(1) → delta(1) → stage_done(1, draft) →
  stage_start(2) → delta(2) → stage_done(2, final) →
  result → done
且不降级、不调用本地模型。
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import features.reverse_prompt as rp


def _make_fake(stage2_error=False):
    """按调用次数区分阶段：第1次=阶段1视觉，第2次=阶段2文本。"""
    state = {"n": 0}
    content1 = ('{"prompt":"P1","negative_prompt":"N1","subject":"S1",'
                '"composition":"C1","style":"ST1","tags":["t1"]}')
    content2 = ('{"final_prompt":"FP1","final_negative":"FN1","subject":"S2",'
                '"composition":"C2","style":"ST2","tags":["t2"]}')

    def _fake(msgs, **kw):
        state["n"] += 1
        if state["n"] == 1:
            yield {"type": "delta", "content": "x"}
            yield {"type": "done", "message": {"content": content1,
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}}}
            return
        if stage2_error:
            yield {"type": "error", "error": "model dead"}
            return
        yield {"type": "delta", "content": "y"}
        yield {"type": "done", "message": {"content": content2,
                "usage": {"prompt_tokens": 5, "completion_tokens": 15, "total_tokens": 20}}}
    return _fake


def _patch_cfg(monkeypatch, cfg):
    """mock _load_online_cfg：配置现从设置页 DB 读取，测试需直接注入。"""
    monkeypatch.setattr(rp, "_load_online_cfg", lambda: dict(cfg))


def test_stream_event_sequence(monkeypatch):
    _patch_cfg(monkeypatch, {"api_key": "fake-key", "model": "vision-model",
                             "base_url": "https://x/v1", "vision_model": "vision-model",
                             "create_model": "vision-model"})
    monkeypatch.setattr(rp, "chat_stream", _make_fake())
    monkeypatch.setattr(rp, "_save_reverse_record",
                        lambda *a, **k: ("rid_123", "/tmp/fake.png"))

    png = b"\x89PNG\r\n\x1a\n" + b"x" * 40
    events = list(rp.reverse_two_stage_stream(png, {"language": "zh"}))

    types = [e["type"] for e in events]
    assert types == ["stage_start", "delta", "stage_done",
                      "stage_start", "delta", "stage_done",
                      "result", "done"], types

    s1 = events[2]
    assert s1["stage"] == 1 and s1["draft"]["prompt"] == "P1"
    assert s1["usage"]["completion_tokens"] == 20

    s2 = events[5]
    assert s2["stage"] == 2 and s2["final"]["final_prompt"] == "FP1"

    res = events[6]
    assert res["type"] == "result"
    assert res["stage1_model"] == "vision-model"
    assert res["stage2_model"] == "vision-model"   # 缺省回落设置默认，非本地
    assert res["final"]["final_prompt"] == "FP1"

    done = events[7]
    assert done["type"] == "done" and done["rid"] == "rid_123"


def test_stream_no_online_errors(monkeypatch):
    """无 Key / 无模型 → 首事件即 error，不静默、不降级本地。"""
    _patch_cfg(monkeypatch, {"api_key": "", "model": "", "base_url": "",
                             "vision_model": "", "create_model": ""})
    monkeypatch.setattr(rp, "chat_stream", _make_fake())
    monkeypatch.setattr(rp, "_save_reverse_record",
                        lambda *a, **k: ("rid_x", "/tmp/x.png"))

    events = list(rp.reverse_two_stage_stream(b"\x89PNG\r\n\x1a\nxxxx", {}))
    assert events and events[0]["type"] == "error"
    assert "在线模型" in (events[0].get("message") or "")


def test_stream_stage2_failure_falls_back(monkeypatch):
    """阶段2 返回 error 事件 → 回退阶段1 草稿且不阻塞（stage_done 带 polish_failed）。"""
    _patch_cfg(monkeypatch, {"api_key": "k", "model": "m", "base_url": "u",
                             "vision_model": "m", "create_model": "m"})
    monkeypatch.setattr(rp, "chat_stream", _make_fake(stage2_error=True))
    monkeypatch.setattr(rp, "_save_reverse_record",
                        lambda *a, **k: ("rid_fb", "/tmp/fb.png"))

    events = list(rp.reverse_two_stage_stream(b"\x89PNG\r\n\x1a\nxxxx", {}))
    types = [e["type"] for e in events]
    assert "result" in types and "done" in types
    s2 = next(e for e in events if e["type"] == "stage_done" and e["stage"] == 2)
    assert s2.get("polish_failed") is True
