# -*- coding: utf-8 -*-
"""创意工坊·多轮迭代润色（方案 B）单元测试。

覆盖（对齐 docs/创意工坊_指标展示与多轮迭代润色_方案.md §3 / §5）：
  1. 追问在同一会话内新增「第 2 轮」节点与记录，历史轮次不丢；
  2. 追问复用上一轮 agent 工作记忆（ctx_json），不重跑主题/意图解析；
  3. ctx_json 缺失的旧会话（本功能上线前）可重建上下文继续追问；
  4. 追问前置校验：进行中 / 未完成 / 超轮次上限一律拒绝（can_refine 单一判定）；
  5. 追问同样记录 token 指标（方案 A 的契约不被破坏）；
  6. 单轮工具调用仍 ≤ 8；
  7. 回归：首轮「用户」记录只写一条（不得重复落库）。

模型调用一律 mock（不消耗真实额度、不依赖网络）。
"""
import os
import sys
import json
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "refine_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "_creative_extras", "creative", "creative.dictionary",
                "creative.sessions", "creative.agent", "creative.stream",
                "creative.tools", "creative.llm"):
        sys.modules.pop(mod, None)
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
                         "arguments": json.dumps({"query": query}, ensure_ascii=False)}}


FINAL_JSON = json.dumps({
    "prompt_zh": "穿旗袍的女子在雨夜街头回眸",
    "prompt_en": "a woman in cheongsam looking back on a rainy night street",
    "negative": "blurry, lowres",
    "variants": ["variant A"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    "missing_tags": [],
}, ensure_ascii=False)

FINAL_JSON_2 = json.dumps({
    "prompt_zh": "红发女子穿旗袍在雨夜街头回眸",
    "prompt_en": "a red-haired woman in cheongsam looking back on a rainy night street",
    "negative": "blurry, lowres",
    "variants": ["variant A2"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    "missing_tags": [],
}, ensure_ascii=False)


def _patch_chat(monkeypatch, seq):
    """把 creative.llm.chat 换成按序返回的假实现（tools=None 视为意图解析调用）。"""
    import creative.llm as llm

    box = {"i": 0}

    def fake_chat(messages, tools=None, **kw):
        if tools is None:                       # 意图解析：不占用主循环序列
            return {"content": "intent ok", "tool_calls": []}
        r = dict(seq[min(box["i"], len(seq) - 1)])
        box["i"] += 1
        return r

    monkeypatch.setattr(llm, "chat", fake_chat)
    return box


def _start_session(db, CS, CA, monkeypatch, seq=None):
    """跑完首轮创作，返回 (conn, session_id, out)。"""
    _patch_chat(monkeypatch, seq or [
        {"content": "先确定主体视觉要素", "tool_calls": [_tool_call("旗袍")]},
        {"content": FINAL_JSON, "tool_calls": []},
    ])
    conn = db.get_conn()
    s = CS.create_session(conn, title="旗袍雨夜", mode="主题",
                          input_data={"text": "穿旗袍女子雨夜回眸"})
    sid = s["session_id"]
    out = CA.start_creation(sid, mode="主题",
                            input_data={"text": "穿旗袍女子雨夜回眸"}, conn=conn)
    return conn, sid, out


# ----------------------------------------------------------------------
# 1. 追问新增第 2 轮（节点/记录/成品均带轮次，历史不丢）
# ----------------------------------------------------------------------
def test_refine_adds_second_round(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, out1 = _start_session(db, CS, CA, monkeypatch)
    try:
        assert out1["prompt_en"], "首轮应产出英文提示词"
        _patch_chat(monkeypatch, [{"content": FINAL_JSON_2, "tool_calls": []}])

        out2 = CA.refine_creation(sid, "把头发改成红色", conn=conn)
        assert out2.get("prompt_en") == "a red-haired woman in cheongsam looking back on a rainy night street"

        row = CS.get_session_row(conn, sid)
        assert int(row["round_no"]) == 2, "追问后轮次应为 2，实际 %s" % row["round_no"]
        assert row["status"] == CS.STATUS_DONE
        assert out2["round"] == 2

        nodes = CS.list_nodes(conn, sid)
        prompt_nodes = [n for n in nodes if n["node_type"] == "提示词产出"]
        assert len(prompt_nodes) == 2, "两轮各一个「提示词产出」节点，实际 %d" % len(prompt_nodes)
        assert prompt_nodes[0]["round_no"] == 1
        assert prompt_nodes[1]["round_no"] == 2
        # 历史轮次不丢：第 1 轮产出仍是原来的
        assert prompt_nodes[0]["content_snapshot"]["prompt_en"] == out1["prompt_en"]

        records = CS.list_records(conn, sid)
        ask = [r for r in records
               if r["type"] == CS.REC_USER and "追问" in (r["summary"] or "")]
        assert len(ask) == 1 and ask[0]["round_no"] == 2, "追问应落一条第 2 轮「用户」记录"
        assert "把头发改成红色" in (ask[0]["full_text"] or "")

        # 上下文已持久化且含本轮追问
        ctx = CS.get_agent_ctx(conn, sid)
        assert ctx, "ctx_json 必须落库（多轮续写的基石）"
        assert any("把头发改成红色" in (m.get("content") or "") for m in ctx)
        assert len(ctx) <= CS.CTX_MAX_MESSAGES
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 2. 追问不重跑主题/意图解析（复用上下文）
# ----------------------------------------------------------------------
def test_refine_skips_theme_and_intent_nodes(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        before = [n["node_type"] for n in CS.list_nodes(conn, sid)]
        assert before.count("主题输入") == 1

        _patch_chat(monkeypatch, [{"content": FINAL_JSON_2, "tool_calls": []}])
        CA.refine_creation(sid, "换成白天", conn=conn)

        after = [n["node_type"] for n in CS.list_nodes(conn, sid)]
        assert after.count("主题输入") == 1, "追问不得再建「主题输入」节点"
        assert after.count("意图解析") == 1, "追问不得再建「意图解析」节点"
        assert after.count("提示词产出") == 2
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 3. 旧会话（无 ctx_json）可重建上下文追问
# ----------------------------------------------------------------------
def test_refine_rebuilds_ctx_for_legacy_session(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        # 完全模拟本功能上线前的会话：无 ctx_json 且 round_no=0
        conn.execute(
            "UPDATE creative_sessions SET ctx_json=NULL, round_no=0 WHERE session_id=?",
            (sid,))
        conn.commit()
        assert CS.get_agent_ctx(conn, sid) == []

        _patch_chat(monkeypatch, [{"content": FINAL_JSON_2, "tool_calls": []}])
        out = CA.refine_creation(sid, "把旗袍换成风衣", conn=conn)
        assert out.get("prompt_en"), "旧会话无 ctx_json 也必须能追问成功"
        # 真实 BUG 回归：round_no=0 的旧会话追问必须算作第 2 轮，
        # 否则与首轮节点撞号 → 前端画布分不出「第 N 轮」。
        assert int(CS.get_session_row(conn, sid)["round_no"]) == 2, \
            "旧会话（round_no=0）追问后轮次必须为 2"

        ctx = CS.get_agent_ctx(conn, sid)
        # 重建上下文 = system + 原始主题 + 上一版产出，再追加追问
        assert any(m.get("role") == "system" for m in ctx)
        assert any("穿旗袍女子雨夜回眸" in (m.get("content") or "") for m in ctx)
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 4. 追问前置校验（can_refine 单一判定，端点与单测共用）
# ----------------------------------------------------------------------
def test_can_refine_guards(env, monkeypatch):
    db, CS, CA, CST = env
    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="空会话", mode="主题",
                              input_data={"text": "x"})
        sid = s["session_id"]

        ok, reason = CA.can_refine(conn, sid)
        assert not ok and "先完成一次创作" in reason, "草稿态不得追问"

        CS.update_session(conn, sid, status=CS.STATUS_RUNNING)
        ok, reason = CA.can_refine(conn, sid)
        assert not ok and "进行中" in reason, "进行中不得追问"

        CS.update_session(conn, sid, status=CS.STATUS_DONE)
        ok, reason = CA.can_refine(conn, sid)
        assert ok and reason == "", "已完成应可追问"

        CS.update_session(conn, sid, status=CS.STATUS_ABORTED)
        assert CA.can_refine(conn, sid)[0], "中断态应可继续追问（手册 §5 B-4）"

        CS.update_session(conn, sid, status=CS.STATUS_DONE,
                          round_no=CA.MAX_REFINE_ROUNDS)
        ok, reason = CA.can_refine(conn, sid)
        assert not ok and "轮次上限" in reason, "超过 MAX_REFINE_ROUNDS 必须拒绝"

        assert not CA.can_refine(conn, "cs_not_exist")[0], "不存在的会话必须拒绝"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 5. 追问同样记录 token 指标（方案 A 契约）
# ----------------------------------------------------------------------
def test_refine_records_token_metrics(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        usage = {"prompt_tokens": 300, "completion_tokens": 120,
                 "prompt_tokens_details": {"cached_tokens": 60}}
        _patch_chat(monkeypatch, [
            {"content": FINAL_JSON_2, "tool_calls": [],
             "usage": usage, "model": "deepseek-refine"},
        ])
        CA.refine_creation(sid, "加一点逆光", conn=conn)

        recs = [r for r in CS.list_records(conn, sid) if r["round_no"] == 2]
        assert recs, "第 2 轮必须有记录"
        with_tok = [r for r in recs if r["in_tokens"] > 0]
        assert with_tok, "追问记录必须带 token 指标，实际 %s" % [
            (r["type"], r["in_tokens"]) for r in recs]
        assert with_tok[0]["in_tokens"] == 300
        assert with_tok[0]["out_tokens"] == 120
        assert with_tok[0]["cache_hit_tokens"] == 60
        assert abs(with_tok[0]["hit_rate"] - 0.2) < 1e-6
        assert with_tok[0]["model"] == "deepseek-refine"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 6. 单轮工具调用仍 ≤ 8（追问不绕过上限）
# ----------------------------------------------------------------------
def test_refine_respects_tool_call_limit(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        always_call = [{"content": "继续查词", "tool_calls": [_tool_call("旗袍")]}]
        _patch_chat(monkeypatch, always_call)
        out = CA.refine_creation(sid, "再多查几次", conn=conn)
        assert out.get("tool_calls") == CA.MAX_TOOL_CALLS, \
            "单轮工具调用必须收敛到上限 8，实际 %s" % out.get("tool_calls")
        search_nodes = [n for n in CS.list_nodes(conn, sid)
                        if n["node_type"] == "词库检索" and n["round_no"] == 2]
        assert len(search_nodes) == CA.MAX_TOOL_CALLS
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 8. 模型失败必须把原因透给用户（不得"点了没反应"）
# ----------------------------------------------------------------------
def test_model_failure_reason_is_surfaced(env, monkeypatch):
    db, CS, CA, CST = env
    import realtime
    import creative.llm as llm

    events = []
    monkeypatch.setattr(realtime, "publish",
                        lambda ch, ev, data=None: events.append((ch, ev, data or {})))

    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        # 模拟在线模型被限流：chat 返回 None，并把平台原始错误留在 llm 里
        err_body = ('HTTP 429: {"error":{"code":"SetLimitExceeded",'
                    '"message":"reached the set inference limit"}}')
        monkeypatch.setattr(llm, "chat", lambda *a, **kw: (
            llm._set_last_error(err_body), None)[1])

        out = CA.refine_creation(sid, "再改改", conn=conn)
        assert out.get("aborted"), "模型失败时追问应中断，实际 %s" % out

        # ① 原因写进思考流（刷新后仍可见）
        recs = [r for r in CS.list_records(conn, sid) if r["type"] == CS.REC_DECISION]
        assert recs and "⚠ 中断" in recs[-1]["summary"], \
            "中断原因必须落成思考流记录，实际 %s" % [r["summary"] for r in recs]
        assert "429" in recs[-1]["full_text"]

        # ② 原因随 WS session_done 下发（前端据此弹窗）
        done = [d for (ch, ev, d) in events
                if ev == "session_done" and d.get("session_id") == sid]
        assert done, "必须推送 session_done"
        assert done[-1]["status"] == CS.STATUS_ABORTED
        assert "429" in (done[-1].get("reason") or ""), \
            "session_done 必须带可读原因，实际 %r" % done[-1].get("reason")
        assert "额度受限" in done[-1]["reason"]

        # ③ 会话回到「中断」，用户可在中断态继续追问
        assert CS.get_session_row(conn, sid)["status"] == CS.STATUS_ABORTED
        assert CA.can_refine(conn, sid)[0], "中断态必须仍可继续追问"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 7. 回归：首轮「用户」记录只落一条（不得 add_record + _push_record 双写）
# ----------------------------------------------------------------------
def test_start_creation_writes_single_user_record(env, monkeypatch):
    db, CS, CA, CST = env
    conn, sid, _ = _start_session(db, CS, CA, monkeypatch)
    try:
        user_recs = [r for r in CS.list_records(conn, sid)
                     if r["type"] == CS.REC_USER]
        assert len(user_recs) == 1, \
            "「用户」记录重复落库（应为 1 条），实际 %d" % len(user_recs)
    finally:
        conn.close()
