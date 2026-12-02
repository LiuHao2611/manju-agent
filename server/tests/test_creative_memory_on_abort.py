# -*- coding: utf-8 -*-
"""创意工坊·记忆提炼触发收口回归（2026-09-11 修复）。

修复点：原先 auto_extract_core 只在 STATUS_DONE（成功完成）时调用，
导致「对话结束」（用户点⏹停止→中断 / 模型 429→中断 / 生成异常→中断）不写记忆。
本文件验证：任意终态（中断 / 异常）都会 best-effort 触发记忆提炼。

模型调用一律 mock（不消耗真实额度、不依赖网络）。
"""
import os
import sys
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "mem_abort_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "_creative_extras", "creative", "creative.dictionary",
                "creative.sessions", "creative.agent", "creative.stream",
                "creative.tools", "creative.llm", "creative.memory"):
        if mod in sys.modules:
            del sys.modules[mod]
    db = importlib.import_module("db")
    db.init_db()
    CS = importlib.import_module("creative.sessions")
    CA = importlib.import_module("creative.agent")
    CST = importlib.import_module("creative.stream")
    yield db, CS, CA, CST
    sys.path.remove(SERVER)


def _tool_call(query, cid="call_1"):
    return {"id": cid,
            "function": {"name": "search_dictionary",
                         "arguments": '{"query": "%s"}' % query}}


def _patch_extract(monkeypatch):
    import creative.memory as CM
    core_calls = []
    note_calls = []

    def fake_extract(conn, session_id, model=None, max_facts=5):
        core_calls.append((session_id, model))
        # 模拟提炼出 2 条核心记忆
        CM.upsert_core_block(conn, "auto_x_1", title="t", content="c",
                              scope="global", source="auto")
        return 2

    def fake_extract_notes(conn, session_id, model=None, max_notes=5):
        note_calls.append((session_id, model))
        CM.add_note(conn, session_id, "自动笔记示例", source="auto")
        return 1

    monkeypatch.setattr(CM, "auto_extract_core", fake_extract)
    monkeypatch.setattr(CM, "auto_extract_notes", fake_extract_notes)
    return core_calls, note_calls


def test_abort_triggers_memory_extract(env, monkeypatch):
    """用户点⏹停止→会话中断，仍应触发记忆提炼 + 笔记沉淀。"""
    db, CS, CA, CST = env
    import creative.llm as llm
    calls, note_calls = _patch_extract(monkeypatch)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="中断提炼")["session_id"]
    finally:
        conn.close()

    def fake_chat(messages, tools=None, **kw):
        CA.request_stop(sid)  # 模拟用户在创作中点了停止
        return {"content": "思考中", "tool_calls": [_tool_call("旗袍")]}

    monkeypatch.setattr(llm, "chat", fake_chat)

    out = CA.start_creation(sid, mode="主题", input_data={"text": "x"})
    assert out.get("aborted") is True, out
    assert calls, "中断会话必须触发 auto_extract_core"
    assert calls[0][0] == sid, calls
    assert note_calls, "中断会话必须触发 auto_extract_notes（笔记自动记录）"
    assert note_calls[0][0] == sid, note_calls


def test_exception_path_triggers_memory_extract(env, monkeypatch):
    """生成异常→会话中断，仍应触发记忆提炼 + 笔记沉淀（best-effort，不阻断）。"""
    db, CS, CA, CST = env
    import creative.llm as llm
    calls, note_calls = _patch_extract(monkeypatch)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="异常提炼")["session_id"]
    finally:
        conn.close()

    # chat 直接抛异常 → start_creation 走 except 分支（标中断）
    def fake_chat(messages, tools=None, **kw):
        raise RuntimeError("模型炸了")

    monkeypatch.setattr(llm, "chat", fake_chat)

    out = CA.start_creation(sid, mode="主题", input_data={"text": "x"})
    assert out.get("error"), "异常应返回 error"
    assert calls, "异常会话必须触发 auto_extract_core"
    assert calls[0][0] == sid, calls
    assert note_calls, "异常会话必须触发 auto_extract_notes"
    assert note_calls[0][0] == sid, note_calls


def test_done_still_extracts(env, monkeypatch):
    """回归保护：成功完成仍提炼记忆 + 笔记（原有行为不被破坏）。"""
    db, CS, CA, CST = env
    import creative.llm as llm
    calls, note_calls = _patch_extract(monkeypatch)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="完成提炼")["session_id"]
    finally:
        conn.close()

    FINAL = ('{"prompt_zh":"x","prompt_en":"x","negative":"","variants":["A"],'
             '"used_tags":[],"missing_tags":[]}')

    def fake_chat(messages, tools=None, **kw):
        # 不带 tool_calls 的收尾回复
        last = messages[-1].get("content", "") if isinstance(messages[-1], dict) else ""
        if isinstance(last, list):
            last = " ".join(str(m.get("content", "")) for m in last)
        return {"content": FINAL}

    monkeypatch.setattr(llm, "chat", fake_chat)

    out = CA.start_creation(sid, mode="主题", input_data={"text": "x"})
    assert out.get("error") is None, out
    assert calls, "完成会话必须触发 auto_extract_core"
    assert note_calls, "完成会话必须触发 auto_extract_notes"
