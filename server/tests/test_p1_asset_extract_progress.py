# -*- coding: utf-8 -*-
"""P1 一键提取资产接入 ProgressEmitter 步骤级进度（设计文档 §4.1 / §4.2）。

机器判定要点：
① emitter 严格按 解析剧本→调用模型识别实体→解析并归一化资产→导演校验（完整性） 顺序推进；
② 模型不可用 / 剧本为空 / 解析失败 → emitter.fail 且 status=failed，不静默；
③ 导演校验真实生效：有对白却 0 角色提取 → meta.missing_assets 非空。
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

    data/manju_app.db 的 create 已配置在线模型（豆包），若不清除，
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
        "extract-x", trace_id="t1", publish_fn=_Collector(),
        steps=["解析剧本", "调用模型识别实体", "解析并归一化资产", "导演校验（完整性）"],
        model="Ollama")


def _emit_names(em):
    return [ev[1].get("step_name") for ev in em._publish.events if ev[0] == "step"]


def test_extract_emits_four_steps_in_order(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps({"roles": [{"name": "张三", "role": "主角"}],
                                                    "scenes": [{"name": "公园"}], "props": []}))
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("张三说：我们去公园。", {"provider": "local", "model": "llama3"}, emitter=em)
    assert _emit_names(em) == ["解析剧本", "调用模型识别实体", "解析并归一化资产", "导演校验（完整性）"]
    assert em.status == "done"
    assert out["roles"][0]["name"] == "张三"
    assert "missing_assets" not in out["meta"]  # 已提取到角色 → 视为完整


def test_extract_model_unavailable_fails_with_progress(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: False)
    monkeypatch.setattr(ai_local, "ollama_list_models", lambda *a, **k: [])
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("故事内容", {"provider": "local", "model": "llama3"}, emitter=em)
    # 推进到「调用模型识别实体」后失败（模型不可用），不静默
    assert _emit_names(em) == ["解析剧本", "调用模型识别实体"]
    assert em.status == "failed"
    assert "error" in out["meta"]


def test_extract_empty_story_fails(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("", {}, emitter=em)
    assert _emit_names(em) == ["解析剧本"]  # 仅解析步骤后失败
    assert em.status == "failed"
    assert out["meta"]["error"] == "剧本为空"


def test_extract_detects_missing_when_zero_roles_but_dialogue(monkeypatch):
    # 模型返回 0 角色，但剧本有明显对白 → 导演完整性校验应发现缺失
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps({"roles": [], "scenes": [], "props": []}))
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("张三说：走。李四说：好。", {"provider": "local", "model": "x"}, emitter=em)
    assert out["meta"]["missing_assets"] == ["张三", "李四"]


def test_extract_no_missing_when_roles_present(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps({"roles": [{"name": "张三"}, {"name": "李四"}],
                                                    "scenes": [], "props": []}))
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("张三说：走。李四说：好。", {"provider": "local", "model": "x"}, emitter=em)
    assert out["meta"].get("missing_assets", []) == []


def test_extract_online_provider_path(monkeypatch):
    # online 路径（非 local）同样推进步骤并最终 done
    captured = {}

    def _fake_online(prompt, mc):
        captured["prompt"] = prompt
        return json.dumps({"roles": [{"name": "王五"}], "scenes": [], "props": []}), {"provider": "openai"}

    monkeypatch.setattr(ai_local, "_call_online_llm", _fake_online)
    em = _make_emitter()
    out = ai_local.extract_assets_from_story("王五说：出发。", {"provider": "openai", "model": "gpt"}, emitter=em)
    assert _emit_names(em)[-1] == "导演校验（完整性）"
    assert em.status == "done"
    assert out["roles"][0]["name"] == "王五"


def test_extract_progress_monotonic(monkeypatch):
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps({"roles": [{"name": "甲"}], "scenes": [], "props": []}))
    em = _make_emitter()
    ai_local.extract_assets_from_story("甲说：嗯。", {"provider": "local", "model": "x"}, emitter=em)
    # 四个 step 事件的 progress 应单调递增
    progs = [ev[1]["progress"] for ev in em._publish.events if ev[0] == "step"]
    assert progs == sorted(progs)
    assert progs[0] == 0.25 and progs[-1] == 1.0


def test_extract_emitter_none_keeps_backward_compat(monkeypatch):
    # 不传 emitter 时行为与旧版一致（同步返回，无 WS 副作用）
    monkeypatch.setattr(ai_local, "ollama_available", lambda model=None: True)
    monkeypatch.setattr(ai_local, "ollama_chat",
                        lambda *a, **k: json.dumps({"roles": [{"name": "赵六"}], "scenes": [], "props": []}))
    out = ai_local.extract_assets_from_story("赵六说：走。", {"provider": "local", "model": "x"})
    assert out["roles"][0]["name"] == "赵六"
    assert "missing_assets" not in out["meta"]
