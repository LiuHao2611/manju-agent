# -*- coding: utf-8 -*-
"""创意工坊·思考流乱码修复 + 轮次连续 回归测试（F1 + F2）。

F1（乱码根因）：收尾轮（chat 直接返回 final JSON，无 tool_calls）曾同时写成
    type=思考（full_text=final JSON）与 type=输出 → 前端把 raw JSON 当「思考过程」显示。
    修复后：收尾轮不写 type=思考（或 full_text 留空），final JSON 只存在于 type=输出。
F2（跳号根因）：refine_creation 原 round_no = max(round_no,1)+1 → 首轮=0 时追问=2（跳号）。
    修复后：round_no = round_no + 1，连续 1→2→3。

模型调用一律 mock（不耗额度、不依赖网络）。
"""
import os
import sys
import json
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "think_fix_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "_creative_extras", "creative", "creative.dictionary",
                "creative.sessions", "creative.agent", "creative.stream",
                "creative.tools", "creative.llm"):
        if mod in sys.modules:
            del sys.modules[mod]
    db = importlib.import_module("db")
    db.init_db()
    CS = importlib.import_module("creative.sessions")
    CA = importlib.import_module("creative.agent")
    yield db, CS, CA
    sys.path.remove(SERVER)


@pytest.fixture()
def ws_events(monkeypatch):
    import realtime
    events = []
    monkeypatch.setattr(realtime, "publish",
                        lambda ch, ev, data=None: events.append((ch, ev, data or {})))
    return events


FINAL_JSON = json.dumps({
    "prompt_zh": "穿旗袍的女子在雨夜街头回眸",
    "prompt_en": "a woman in cheongsam looking back on a rainy night street",
    "negative": "blurry, lowres",
    "variants": ["variant A", "variant B"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    "missing_tags": [{"zh": "雨痕玻璃", "en": "", "category": "材质",
                      "reason": "雨夜车窗前景需要", "confidence": 0.85}],
}, ensure_ascii=False)


def _fake_chat_final(messages, tools=None, temperature=0.7, max_tokens=2400,
                     model=None, **kwargs):
    """收尾轮：直接返回 final JSON，无 tool_calls、无 reasoning。

    签名须与 creative.llm.chat 保持一致（含会话级 model 覆盖参数），否则会被
    意图解析/主循环以关键字实参调用时 TypeError（2026-09-15 与生产代码对齐）。
    """
    return {"content": FINAL_JSON, "tool_calls": [],
            "usage": {"prompt_tokens": 10, "completion_tokens": 30},
            "model": "fake-model"}


def _records(conn, sid, type_):
    return conn.execute(
        "SELECT record_id, type, summary, full_text, reasoning FROM creative_records "
        "WHERE session_id=? AND type=?", (sid, type_)).fetchall()


# ----------------------------------------------------------------------
# F1：思考流不重复写 final JSON（乱码根因）
# ----------------------------------------------------------------------
def test_think_record_not_duplicate_final_json(env, ws_events, monkeypatch):
    db, CS, CA = env
    import creative.llm as llm
    monkeypatch.setattr(llm, "chat", _fake_chat_final)
    monkeypatch.setattr(llm, "chat_stream", None)

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="t", mode="主题",
                              input_data={"text": "测试主题"})
        sid = s["session_id"]
        out = CA.start_creation(sid, mode="主题",
                                input_data={"text": "测试主题"}, conn=conn, stream=False)
        # 产出成功
        assert out.get("prompt_zh"), "start_creation 应产出 prompt_zh"

        # 【F1 核心】思考记录不得包含 final JSON（raw JSON 当思考显示 = 乱码）
        thinks = _records(conn, sid, CS.REC_THINK)
        for t in thinks:
            ft = t[3] or ""
            assert "prompt_zh" not in ft, "思考记录 full_text 不应含 final JSON（乱码根因）"
            assert "prompt_en" not in ft, "思考记录 full_text 不应含 final JSON"

        # 输出记录应包含 final JSON
        outputs = _records(conn, sid, CS.REC_OUTPUT)
        assert outputs, "应有 type=输出 记录"
        assert "prompt_zh" in (outputs[0][3] or ""), "输出记录应含 final JSON"
    finally:
        conn.close()


def test_think_record_keeps_reasoning_when_present(env, ws_events, monkeypatch):
    """有 reasoning（深度思考模型）时，思考记录应保留推理链（full_text 留空，不存 final JSON）。"""
    db, CS, CA = env
    import creative.llm as llm

    def fake_chat_with_reasoning(messages, tools=None, temperature=0.7,
                                 max_tokens=2400, model=None, **kwargs):
        return {"content": FINAL_JSON, "tool_calls": [],
                "reasoning_content": "我先分析主题…再决定构图…",
                "usage": {"prompt_tokens": 10, "completion_tokens": 30},
                "model": "fake-r1"}

    monkeypatch.setattr(llm, "chat", fake_chat_with_reasoning)
    monkeypatch.setattr(llm, "chat_stream", None)

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="t", mode="主题",
                              input_data={"text": "测试主题"})
        sid = s["session_id"]
        CA.start_creation(sid, mode="主题", input_data={"text": "测试主题"},
                          conn=conn, stream=False)
        thinks = _records(conn, sid, CS.REC_THINK)
        assert thinks, "有 reasoning 时应写一条思考记录"
        t = thinks[0]
        assert "prompt_zh" not in (t[3] or ""), "思考 full_text 不应是 final JSON"
        assert "我先分析主题" in (t[4] or ""), "思考记录应保留 reasoning 推理链"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# F2：轮次连续（不跳号）
# ----------------------------------------------------------------------
def test_refine_round_no_continuous(env, ws_events, monkeypatch):
    db, CS, CA = env
    import creative.llm as llm
    monkeypatch.setattr(llm, "chat", _fake_chat_final)
    monkeypatch.setattr(llm, "chat_stream", None)

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="t", mode="主题",
                              input_data={"text": "x"})
        sid = s["session_id"]
        CA.start_creation(sid, mode="主题", input_data={"text": "x"},
                          conn=conn, stream=False)
        assert int((CS.get_session_row(conn, sid) or {}).get("round_no") or 0) == 1, \
            "首轮 round_no 应为 1"

        CA.refine_creation(sid, "改红色", conn=conn, stream=False)
        assert int((CS.get_session_row(conn, sid) or {}).get("round_no") or 0) == 2, \
            "第 1 次追问 round_no 应为 2（不跳号）"

        CA.refine_creation(sid, "改雪天", conn=conn, stream=False)
        assert int((CS.get_session_row(conn, sid) or {}).get("round_no") or 0) == 3, \
            "第 2 次追问 round_no 应为 3（不跳号）"

        rns = [int(r[0]) for r in conn.execute(
            "SELECT DISTINCT round_no FROM creative_records WHERE session_id=?",
            (sid,)).fetchall()]
        assert sorted(rns) == [1, 2, 3], "记录轮次号应连续 1/2/3，无跳号"
    finally:
        conn.close()


def test_refine_round_no_continuous_on_legacy_zero(env, ws_events, monkeypatch):
    """旧会话首轮 round_no=0（功能上线前数据）→ 追问应连续 1/2，不跳到 2。"""
    db, CS, CA = env
    import creative.llm as llm
    monkeypatch.setattr(llm, "chat", _fake_chat_final)
    monkeypatch.setattr(llm, "chat_stream", None)

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="t", mode="主题",
                              input_data={"text": "x"})
        sid = s["session_id"]
        # 模拟旧会话：首轮节点 round_no 写 0
        CA.start_creation(sid, mode="主题", input_data={"text": "x"},
                          conn=conn, stream=False)
        conn.execute("UPDATE creative_sessions SET round_no=0 WHERE session_id=?", (sid,))
        conn.commit()

        CA.refine_creation(sid, "改红色", conn=conn, stream=False)
        assert int((CS.get_session_row(conn, sid) or {}).get("round_no") or 0) == 1, \
            "旧会话首轮=0 时第 1 次追问应为 1（连续，不跳到 2）"
    finally:
        conn.close()
