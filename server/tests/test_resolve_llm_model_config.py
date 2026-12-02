# -*- coding: utf-8 -*-
"""_resolve_llm_model_config 融合逻辑机器判定测试。

覆盖「后端已配置在线模型，前端却传 local（过期缓存/默认回退）覆盖」的修复：
- 前端 local + 后端 online 完整 → 优先后端 online（修复目标）
- 前端 local + 后端 local → 尊重前端 local（本地调用链不受影响）
- 前端 online → 透传（透传 > settings）
- 前端 None + 后端 online → 用后端 online
- 前端 local + 后端 online 不完整 → 尊重前端 local（不误纠）
- purpose=planning → 读取 planning 配置
"""
import pytest

from ai_local import _resolve_llm_model_config


def _db_cfg(provider, model="", api_base="", api_key=""):
    return {"provider": provider, "model": model, "apiBase": api_base, "apiKey": api_key}


def test_frontend_local_db_online_complete_uses_db_online(monkeypatch):
    db = _db_cfg("online", "doubao-seed-2-1-turbo-260628",
                 "https://ark.cn-beijing.volces.com/api/v3", "ark-key")
    monkeypatch.setattr("ai_local._get_llm_model_config", lambda purpose="create": db)
    out = _resolve_llm_model_config({"provider": "local", "model": "qwen2.5:7b"}, "create")
    assert out["provider"] == "online"
    assert out["model"] == "doubao-seed-2-1-turbo-260628"
    assert out["apiBase"] == "https://ark.cn-beijing.volces.com/api/v3"
    assert out["apiKey"] == "ark-key"


def test_frontend_local_db_local_keeps_local(monkeypatch):
    db = _db_cfg("local", "qwen2.5:7b", "http://127.0.0.1:11434")
    monkeypatch.setattr("ai_local._get_llm_model_config", lambda purpose="create": db)
    out = _resolve_llm_model_config({"provider": "local", "model": "qwen2.5:7b"}, "create")
    assert out["provider"] == "local"
    assert out["model"] == "qwen2.5:7b"


def test_frontend_online_passthrough(monkeypatch):
    db = _db_cfg("online", "doubao", "https://ark.cn-beijing.volces.com/api/v3", "ark-key")
    monkeypatch.setattr("ai_local._get_llm_model_config", lambda purpose="create": db)
    mc = {"provider": "online", "model": "custom-model",
          "apiBase": "https://x/api/v3", "apiKey": "k"}
    out = _resolve_llm_model_config(mc, "create")
    assert out["provider"] == "online"
    assert out["model"] == "custom-model"


def test_frontend_none_db_online_uses_db(monkeypatch):
    db = _db_cfg("online", "doubao", "https://ark.cn-beijing.volces.com/api/v3", "ark-key")
    monkeypatch.setattr("ai_local._get_llm_model_config", lambda purpose="create": db)
    out = _resolve_llm_model_config(None, "create")
    assert out["provider"] == "online"
    assert out["model"] == "doubao"


def test_frontend_local_db_online_incomplete_keeps_local(monkeypatch):
    # 后端 online 但 model/apiBase 为空 → 不满足「完整在线」，不纠偏
    db = _db_cfg("online", "", "", "ark-key")
    monkeypatch.setattr("ai_local._get_llm_model_config", lambda purpose="create": db)
    out = _resolve_llm_model_config({"provider": "local", "model": "qwen2.5:7b"}, "create")
    assert out["provider"] == "local"
    assert out["model"] == "qwen2.5:7b"


def test_planning_purpose_reads_planning_config(monkeypatch):
    db = _db_cfg("online", "doubao-planning",
                 "https://ark.cn-beijing.volces.com/api/v3", "ark-key")
    seen = {}

    def fake_get(purpose="create"):
        seen["purpose"] = purpose
        return db

    monkeypatch.setattr("ai_local._get_llm_model_config", fake_get)
    out = _resolve_llm_model_config({"provider": "local", "model": "qwen2.5:7b"}, "planning")
    assert seen["purpose"] == "planning"
    assert out["model"] == "doubao-planning"


def test_real_db_create_is_online_and_resolves_local_to_online():
    """真实库集成验证：当前 data/manju_app.db 的 create 已配置在线模型，
    前端误传 local（过期缓存回退）时应纠正为 online，而非走本地 Ollama。"""
    from ai_local import _get_llm_model_config
    db_cfg = _get_llm_model_config("create")
    assert db_cfg["provider"] == "online", "create 配置应为 online，实际: %s" % db_cfg
    assert db_cfg["model"], "在线 model 应为非空，实际: %s" % db_cfg
    assert db_cfg["apiBase"], "在线 apiBase 应为非空，实际: %s" % db_cfg
    out = _resolve_llm_model_config({"provider": "local", "model": "qwen2.5:7b"}, "create")
    assert out["provider"] == "online"
    assert out["model"] == db_cfg["model"]
    assert out["apiBase"] == db_cfg["apiBase"]
