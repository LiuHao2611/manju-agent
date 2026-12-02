# -*- coding: utf-8 -*-
"""P1 剧本扩写（设计文档 §4.1 / §5.1）机器判定测试。

机器判定：全部断言 + 非零退出码。覆盖：
- expand_story 步骤级进度（ProgressEmitter 4 步：解析原文→生成设定总表→生成分场描述→导演校验）
- LLM 产出路径：结构化 detailed_story（setting + scenes 齐全）
- 模板展开（_template_expand_story，纯规则逻辑不依赖模型）：仍产出真实可用 detailed_story
- 模型不可用（无 Ollama / 模型不存在）：expand_story 抛 ModelUnavailableError，不再静默兜底
- 空剧本：返回 detailed_story=None 且不静默
"""
import json

import pytest

import ai_local
from ai_local import (
    expand_story,
    _template_expand_story,
    _expanded_story_valid,
    _normalize_expanded_story,
)
from progress import ProgressEmitter


# 假模型层：避免测试真实访问本地/在线模型（项目默认 modelSettings.create 为在线 doubao）
_VALID_STORY_JSON = json.dumps({
    "setting": {
        "characters": [{"name": "张三", "role": "主角", "desc": "青年"}],
        "tone": "青春", "theme": "勇气", "conflict": "抉择",
    },
    "scenes": [
        {"title": "相遇", "summary": "张三在咖啡馆遇到李四", "characters": ["张三"],
         "location": "咖啡馆", "beat": "开场"},
        {"title": "分别", "summary": "两人告别", "characters": ["张三", "李四"],
         "location": "街角", "beat": "结尾"},
    ],
})


def _fake_online_ok(prompt, cfg):
    return _VALID_STORY_JSON, {"provider": "online", "model": cfg.get("model")}


def _fake_online_fail(prompt, cfg):
    return None, {"error": "模拟：模型不可用"}


def _raise_unavailable(*args, **kwargs):
    raise ai_local.ModelUnavailableError("模拟：模型不可用")


def _patch_fake_model_ok(monkeypatch):
    """把本地 + 在线模型层全部替换为假实现（返回有效 JSON），不访问任何真实模型。

    项目 settings.modelSettings.create 为本地 qwen3.5:9b，但不同环境下也可能被覆盖为在线；
    为保证测试确定性，本地（ollama_available/ollama_chat）与在线（_call_online_llm）一并 patch。
    """
    monkeypatch.setattr(ai_local, "ollama_available", lambda *a, **k: True)
    monkeypatch.setattr(ai_local, "ollama_chat", lambda *a, **k: _VALID_STORY_JSON)
    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online_ok)


class _Collector:
    """收集 ProgressEmitter 经 publish_fn 推的事件（替代 realtime.publish）。"""
    def __init__(self):
        self.events = []

    def __call__(self, channel, event, data):
        self.events.append({"channel": channel, "event": event, "data": data})

    def by_event(self, event):
        return [e for e in self.events if e["event"] == event]


def _make_emitter():
    c = _Collector()
    em = ProgressEmitter(
        "expand-test", trace_id="a" * 32,
        steps=["解析原文", "生成设定总表", "生成分场描述", "导演校验"],
        publish_fn=c)
    return em, c


# ---------------------------------------------------------------------------
# 1. 步骤级进度：4 步齐全 + 顺序正确
# ---------------------------------------------------------------------------
def test_emitter_emits_four_steps_in_order(monkeypatch):
    _patch_fake_model_ok(monkeypatch)
    em, c = _make_emitter()
    expand_story("张三和李四在咖啡馆相遇。", emitter=em)
    steps = c.by_event("step")
    assert len(steps) == 4, steps
    names = [s["data"]["step_name"] for s in steps]
    assert names == ["解析原文", "生成设定总表", "生成分场描述", "导演校验"], names
    # 进度真实来自步骤游标（0..3 / 4）
    assert steps[-1]["data"]["progress"] == pytest.approx(1.0)
    # 终态 completed
    assert c.by_event("completed"), "应推送 completed 终态"


def test_emitter_start_and_done_events(monkeypatch):
    _patch_fake_model_ok(monkeypatch)
    em, c = _make_emitter()
    expand_story("一个关于勇气的故事。", emitter=em)
    starts = c.by_event("start")
    assert len(starts) == 1
    assert starts[0]["data"]["status"] == "running"
    assert c.by_event("completed"), "应有 completed 事件"


# ---------------------------------------------------------------------------
# 2. 诚实模板兜底：无 LLM / 解析失败仍产出真实 detailed_story
# ---------------------------------------------------------------------------
def test_template_expand_story_produces_valid_story():
    """模板展开（_template_expand_story）仍产出真实结构化 detailed_story（纯规则逻辑，不依赖模型）。"""
    story = "第一场：张三说：我们走吧。李四说：再等等。\n第二场：张三和李四在山顶看日出。"
    ds = _template_expand_story(story)
    assert _expanded_story_valid(ds), "模板展开产出必须达到可消费最低标准"
    setting = ds["setting"]
    assert isinstance(setting["characters"], list) and setting["characters"], "应提取出角色"
    names = [c["name"] for c in setting["characters"]]
    assert "张三" in names and "李四" in names, names
    assert len(ds["scenes"]) >= 2, "应按段落拆出至少 2 场"
    assert all(s.get("title") for s in ds["scenes"]), "每场应有标题"


def test_expand_story_raises_when_model_unavailable(monkeypatch):
    """模型不可用（无 Ollama / 模型不存在）时，expand_story 必须抛 ModelUnavailableError，不再静默兜底。

    通过 monkeypatch 模型层（ollama_chat 与 _call_online_llm 均模拟不可用）模拟「模型不可用」，
    不真正访问本地/在线模型。
    """
    monkeypatch.setattr(ai_local, "ollama_chat", _raise_unavailable)
    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online_fail)
    with pytest.raises(ai_local.ModelUnavailableError):
        expand_story("王五独自旅行。王五说：路还长。",
                     model_config={"provider": "local", "model": "x"})


# ---------------------------------------------------------------------------
# 3. 空剧本：不静默，返回 None
# ---------------------------------------------------------------------------
def test_empty_story_returns_none_and_fails():
    em, c = _make_emitter()
    out = expand_story("   ", emitter=em)
    assert out["detailed_story"] is None
    fails = c.by_event("failed")
    assert fails, "空剧本应推 failed（不静默）"
    assert "剧本为空" in fails[0]["data"]["log"]


# ---------------------------------------------------------------------------
# 4. 字段规范化：缺省字段补齐（禁只传名称）
# ---------------------------------------------------------------------------
def test_normalize_fills_missing_fields():
    raw = {"scenes": [{"title": "开场", "summary": "夜，城市。"}]}
    norm = _normalize_expanded_story(raw)
    assert norm["setting"]["characters"] == []          # 缺失补空列表（非缺失 key）
    assert norm["setting"]["tone"]                       # 缺省补默认串，非空
    assert norm["setting"]["theme"]
    assert norm["setting"]["conflict"]
    assert norm["scenes"][0]["title"] == "开场"
    assert norm["scenes"][0]["characters"] == []


def test_valid_detects_bad_payload():
    assert _expanded_story_valid(None) is False
    assert _expanded_story_valid({"scenes": []}) is False
    assert _expanded_story_valid({"scenes": [{"title": "x"}]}) is True


# ---------------------------------------------------------------------------
# 5. 模板解析健壮性
# ---------------------------------------------------------------------------
def test_template_handles_no_dialogue():
    ds = _template_expand_story("全文只是一段环境描写，没有对话。")
    assert ds["scenes"] and ds["scenes"][0]["title"]
    assert isinstance(ds["setting"]["characters"], list)
