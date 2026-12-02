# -*- coding: utf-8 -*-
"""创意工坊·创作会话与 Agent 引擎（M2-1 / M2-2 / M3-2）单元测试。

覆盖：
  1. 会话四表建立 + CRUD + 导出 + 删除级联（刷新不丢，手册 M3-2）；
  2. Agent 循环：思考→调工具→观察→产出，落节点/记录（决策①细粒度）；
  3. 工具调用 ≤8 次上限（手册 M2-1 硬指标）；
  4. 查不到 → missing_tags（禁止编造词条）；
  5. Function Calling 不可用时降级为 SEARCH[...] 文本标记协议（REDUN-01）；
  6. [⏹停止] 中断：已完成节点保留，状态标"中断"；
  7. WS 五类事件推送（实时进度铁律）+ 断线重连拉全量可对账；
  8. chips 变更只记节点、不重跑（决策③）；
  9. 缺词 [载入] → 进审核待办。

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
    db_file = str(tmp_path / "agent_test.db")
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
    CST = importlib.import_module("creative.stream")
    extras = importlib.import_module("_creative_extras")
    yield db, CS, CA, CST, extras
    sys.path.remove(SERVER)


@pytest.fixture()
def ws_events(monkeypatch):
    """拦截 realtime.publish，收集 (channel, event, data)。"""
    import realtime
    events = []
    monkeypatch.setattr(realtime, "publish",
                        lambda ch, ev, data=None: events.append((ch, ev, data or {})))
    return events


def _tool_call(query, cid="call_1"):
    return {"id": cid,
            "function": {"name": "search_dictionary",
                         "arguments": json.dumps({"query": query}, ensure_ascii=False)}}


FINAL_JSON = json.dumps({
    "prompt_zh": "穿旗袍的女子在雨夜街头回眸",
    "prompt_en": "a woman in cheongsam looking back on a rainy night street",
    "negative": "blurry, lowres",
    "variants": ["variant A", "variant B"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    "missing_tags": [{"zh": "雨痕玻璃", "en": "", "category": "材质",
                      "reason": "雨夜车窗前景需要", "confidence": 0.85}],
}, ensure_ascii=False)


# ----------------------------------------------------------------------
# 1. 会话 CRUD
# ----------------------------------------------------------------------
def test_session_crud_roundtrip(env):
    db, CS, CA, CST, extras = env
    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="旗袍雨夜", mode="主题",
                              input_data={"text": "穿旗袍女子雨夜回眸"})
        sid = s["session_id"]
        assert s["status"] == CS.STATUS_DRAFT

        CS.add_node(conn, sid, "主题输入", title="穿旗袍女子雨夜回眸", status="完成")
        CS.add_record(conn, sid, CS.REC_USER, summary="穿旗袍女子雨夜回眸")
        CS.add_output(conn, sid, "/file/x.png", variant="主图", params={"seed": 1})

        got = CS.get_session(conn, sid)
        assert got["title"] == "旗袍雨夜"
        assert len(got["nodes"]) == 1
        assert len(got["records"]) == 1
        assert len(got["outputs"]) == 1
        assert got["input"]["text"] == "穿旗袍女子雨夜回眸"

        # 重命名 + 归档
        CS.update_session(conn, sid, title="旗袍雨夜 v2", status=CS.STATUS_ARCHIVED)
        got2 = CS.get_session(conn, sid)
        assert got2["title"] == "旗袍雨夜 v2"
        assert got2["status"] == CS.STATUS_ARCHIVED

        # 导出含全过程
        exp = CS.export_session(conn, sid)
        assert exp["nodes"] and exp["records"] and exp["outputs"]

        # 删除级联（子节点/记录/成品一并清理）
        CS.delete_session(conn, sid)
        assert CS.get_session(conn, sid) is None
        assert CS.list_nodes(conn, sid) == []
        assert CS.list_records(conn, sid) == []
        assert CS.list_outputs(conn, sid) == []
    finally:
        conn.close()


def test_session_illegal_status_rejected(env):
    db, CS, CA, CST, extras = env
    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="t")
        with pytest.raises(ValueError):
            CS.update_session(conn, s["session_id"], status="瞎写状态")
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 2. Agent 循环（mock 模型）
# ----------------------------------------------------------------------
def test_agent_loop_calls_tool_and_produces_prompt(env, ws_events, monkeypatch):
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    seq = [
        {"content": "先确定主体视觉要素", "tool_calls": [_tool_call("旗袍")]},
        {"content": FINAL_JSON, "tool_calls": []},
    ]
    calls = []

    def fake_chat(messages, tools=None, **kw):
        if tools is None:
            # 意图解析调用（注册工具前的一次 chat，无 tools）返回中性消息，
            # 避免占用主循环 seq 导致 off-by-one
            return {"content": "intent ok", "tool_calls": []}
        calls.append({"n": len(calls), "tools": bool(tools)})
        return seq[min(len(calls) - 1, len(seq) - 1)]

    monkeypatch.setattr(llm, "chat", fake_chat)

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title="旗袍雨夜", mode="主题")
        sid = s["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题",
                            input_data={"text": "穿旗袍女子雨夜回眸"})

    assert "error" not in out, out
    assert out["prompt_en"].startswith("a woman in cheongsam"), out
    assert out["tool_calls"] == 1, "应发生 1 次工具调用，实际 %s" % out.get("tool_calls")
    assert any(t["zh"] == "旗袍" for t in out["used_tags"]), out["used_tags"]
    assert calls[0]["tools"] is True, "首轮必须注册工具"

    conn = db.get_conn()
    try:
        s2 = CS.get_session(conn, sid)
    finally:
        conn.close()
    assert s2["status"] == CS.STATUS_DONE, "完成后状态应为已完成，实际 %s" % s2["status"]

    types = [n["node_type"] for n in s2["nodes"]]
    assert "主题输入" in types
    assert "词库检索" in types, "细粒度：每次工具调用一个节点（决策①），实际 %s" % types
    assert "提示词产出" in types

    # 思考流记录：摘要 + 全文两级（决策②）
    thinks = [r for r in s2["records"] if r["type"] == CS.REC_THINK]
    assert thinks and thinks[0]["summary"] and thinks[0]["full_text"], "思考记录需摘要+全文两级"

    # WS 事件：node_update / record_append / tool_result / session_done
    chans = {c for c, _, _ in ws_events}
    assert "creative:%s" % sid in chans, "必须推 creative:{session_id}，实际 %s" % chans
    evs = {e for _, e, _ in ws_events}
    for e in (CST.EVENT_NODE_UPDATE, CST.EVENT_RECORD_APPEND,
              CST.EVENT_TOOL_RESULT, CST.EVENT_SESSION_DONE):
        assert e in evs, "缺少 WS 事件 %s，实际 %s" % (e, evs)

    # 每个事件都要带 trace_id（手册：可对账）
    for _, e, d in ws_events:
        assert d.get("trace_id"), "事件 %s 缺 trace_id" % e


def test_tool_call_limit_is_eight(env, monkeypatch):
    """手册 M2-1：单会话工具调用 ≤8 次，超限强制输出。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    def fake_chat(messages, tools=None, **kw):
        # 永远要求调工具 —— 引擎必须在 8 次后强制收尾
        return {"content": "继续查", "tool_calls": [_tool_call("词%d" % len(messages))]}

    monkeypatch.setattr(llm, "chat", fake_chat)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="上限测试")["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题", input_data={"text": "测试"})
    assert out.get("tool_calls", 0) <= CA.MAX_TOOL_CALLS, \
        "工具调用必须 ≤8，实际 %s" % out.get("tool_calls")
    assert out.get("tool_calls") == CA.MAX_TOOL_CALLS, \
        "应恰好用满 8 次后强制输出，实际 %s" % out.get("tool_calls")


def test_missing_tag_recorded_when_not_found(env, monkeypatch):
    """查不到 → 记 missing_tags，禁止编造。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    seq = [
        {"content": "查一下雨痕玻璃", "tool_calls": [_tool_call("不存在的词xyzq")]},
        {"content": FINAL_JSON, "tool_calls": []},
    ]
    n = {"i": 0}

    def fake_chat(messages, tools=None, **kw):
        if tools is None:
            return {"content": "intent ok", "tool_calls": []}
        r = seq[min(n["i"], len(seq) - 1)]
        n["i"] += 1
        return r

    monkeypatch.setattr(llm, "chat", fake_chat)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="缺词")["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题", input_data={"text": "雨夜车窗"})
    assert out["missing_tags"], "未命中必须记入 missing_tags"
    mt = out["missing_tags"][0]
    assert mt["zh"] == "不存在的词xyzq"
    assert "reason" in mt, "missing 必须带理由"

    conn = db.get_conn()
    try:
        s = CS.get_session(conn, sid)
    finally:
        conn.close()
    tools_rec = [r for r in s["records"] if r["type"] == CS.REC_TOOL]
    assert tools_rec
    assert tools_rec[0]["tool_data"]["hit"] is False, "工具记录须如实标记未命中"


def test_fallback_to_text_marker_protocol(env, monkeypatch):
    """模型不支持 Function Calling → 降级识别 SEARCH[...]（REDUN-01）。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    seq = [
        {"content": "我需要查词 SEARCH[旗袍]", "tool_calls": []},   # 无 tool_calls
        {"content": FINAL_JSON, "tool_calls": []},
    ]
    n = {"i": 0}

    def fake_chat(messages, tools=None, **kw):
        if tools is None:
            return {"content": "intent ok", "tool_calls": []}
        r = seq[min(n["i"], len(seq) - 1)]
        n["i"] += 1
        return r

    monkeypatch.setattr(llm, "chat", fake_chat)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="降级")["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题", input_data={"text": "旗袍"})
    assert out.get("tool_calls", 0) >= 1, "降级通道应触发至少 1 次检索"
    assert any(t["en"] == "cheongsam" for t in out["used_tags"]), out["used_tags"]


def test_stop_aborts_and_keeps_progress(env, monkeypatch):
    """[⏹停止]：状态标"中断"，已完成的节点/记录保留（手册 10.1①）。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="中断")["session_id"]
    finally:
        conn.close()

    def fake_chat(messages, tools=None, **kw):
        # 模拟"用户在创作进行中点了 [⏹停止]"（下一轮循环开头被检测到）
        CA.request_stop(sid)
        return {"content": "思考中", "tool_calls": [_tool_call("旗袍")]}

    monkeypatch.setattr(llm, "chat", fake_chat)

    out = CA.start_creation(sid, mode="主题", input_data={"text": "x"})
    assert out.get("aborted") is True, out

    conn = db.get_conn()
    try:
        s = CS.get_session(conn, sid)
    finally:
        conn.close()
    assert s["status"] == CS.STATUS_ABORTED, s["status"]
    assert s["nodes"], "已完成的节点必须保留"


def test_model_failure_marks_aborted(env, monkeypatch):
    """模型无响应 → 会话标中断 + 记日志，禁止静默吞（CLOSE-02）。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm
    monkeypatch.setattr(llm, "chat", lambda *a, **k: None)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="失败")["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题", input_data={"text": "x"})
    assert out.get("aborted") is True, out
    conn = db.get_conn()
    try:
        assert CS.get_session(conn, sid)["status"] == CS.STATUS_ABORTED
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 3. chips 变更 / 缺词载入（决策③ + M1-2 闭环）
# ----------------------------------------------------------------------
def test_tag_change_only_adds_node(env, ws_events):
    """决策③：chips 变更只记"词条变更"节点，不触发重跑。"""
    db, CS, CA, CST, extras = env
    from fastapi import FastAPI, APIRouter, Request
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from common import ApiError, envelope

    app = FastAPI()

    @app.exception_handler(ApiError)
    async def _h(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.http_status,
                            content=envelope(exc.code, None, exc.message, ""))

    router = APIRouter(prefix="/api/v1")
    extras.register(router)
    app.include_router(router)
    client = TestClient(app)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="chips")["session_id"]
    finally:
        conn.close()

    r = client.post("/api/v1/creative/session/%s/tag_change" % sid,
                    json={"added": ["逆光"], "removed": ["雨夜"]})
    assert r.status_code == 200, r.text
    node = r.json()["data"]["node"]
    assert node["node_type"] == "词条变更"
    assert node["content_snapshot"]["added"] == ["逆光"]
    assert "不可从该节点重跑" in node["content_snapshot"]["hint"]

    conn = db.get_conn()
    try:
        s = CS.get_session(conn, sid)
    finally:
        conn.close()
    assert s["status"] == CS.STATUS_DRAFT, "词条变更不得改变/触发创作状态"


def test_missing_submit_enters_review_queue(env):
    db, CS, CA, CST, extras = env
    from fastapi import FastAPI, APIRouter, Request
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from common import ApiError, envelope

    app = FastAPI()

    @app.exception_handler(ApiError)
    async def _h(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.http_status,
                            content=envelope(exc.code, None, exc.message, ""))

    router = APIRouter(prefix="/api/v1")
    extras.register(router)
    app.include_router(router)
    client = TestClient(app)

    r = client.post("/api/v1/creative/session/missing/submit",
                    json={"zh": "雨痕玻璃", "en": "rain streaks on glass",
                          "category": "材质", "reason": "雨夜车窗前景需要"})
    assert r.status_code == 200, r.text
    body = r.json()["data"]
    assert body["director_verdict"] == "建议通过", body

    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM creative_lexicon_pending WHERE zh='雨痕玻璃'").fetchone()
    finally:
        conn.close()
    assert row, "缺词载入必须进审核待办"
    assert row["source"] == "创作发现", "来源须标记为创作发现，实际 %r" % row["source"]


# ----------------------------------------------------------------------
# 4. 会话端点 + 断线重连可重放
# ----------------------------------------------------------------------
def test_session_endpoints_and_replay(env):
    db, CS, CA, CST, extras = env
    from fastapi import FastAPI, APIRouter, Request
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from common import ApiError, envelope

    app = FastAPI()

    @app.exception_handler(ApiError)
    async def _h(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.http_status,
                            content=envelope(exc.code, None, exc.message, ""))

    router = APIRouter(prefix="/api/v1")
    extras.register(router)
    app.include_router(router)
    client = TestClient(app)

    r = client.post("/api/v1/creative/session/create",
                    json={"title": "会话A", "mode": "主题", "input": {"text": "t"}})
    assert r.status_code == 200, r.text
    sid = r.json()["data"]["session"]["session_id"]

    r2 = client.get("/api/v1/creative/session/%s" % sid)
    assert r2.status_code == 200 and r2.json()["data"]["session"]["title"] == "会话A"

    r3 = client.patch("/api/v1/creative/session/%s" % sid, json={"title": "会话A2"})
    assert r3.status_code == 200 and r3.json()["data"]["session"]["title"] == "会话A2"

    r4 = client.get("/api/v1/creative/session/list")
    assert r4.status_code == 200 and r4.json()["data"]["count"] >= 1

    # 断线重连：拉详情即可完整重放节点/记录（不依赖 WS 增量）
    r5 = client.get("/api/v1/creative/session/%s/export" % sid)
    assert r5.status_code == 200
    assert "exported_at" in r5.json()["data"]["session"]

    r6 = client.delete("/api/v1/creative/session/%s" % sid)
    assert r6.status_code == 200 and r6.json()["data"]["deleted"] == 1
    # 幂等：再删一次 deleted=0 不报错
    r7 = client.delete("/api/v1/creative/session/%s" % sid)
    assert r7.status_code == 200 and r7.json()["data"]["deleted"] == 0

    r8 = client.get("/api/v1/creative/session/%s" % sid)
    assert r8.status_code == 404, "已删除会话应 404（raise 而非 ok 包错误）"


def test_start_requires_non_empty_input(env):
    db, CS, CA, CST, extras = env
    from fastapi import FastAPI, APIRouter, Request
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from common import ApiError, envelope

    app = FastAPI()

    @app.exception_handler(ApiError)
    async def _h(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.http_status,
                            content=envelope(exc.code, None, exc.message, ""))

    router = APIRouter(prefix="/api/v1")
    extras.register(router)
    app.include_router(router)
    client = TestClient(app)

    sid = client.post("/api/v1/creative/session/create",
                      json={"title": "空输入"}).json()["data"]["session"]["session_id"]
    r = client.post("/api/v1/creative/session/%s/start" % sid, json={"mode": "主题"})
    assert r.status_code == 400, "空输入应 400（手册 2.1），实际 %d" % r.status_code


# ----------------------------------------------------------------------
# 5. 指标展示（模型名 / 耗时 / 输入·输出 token / 命中 token / 命中率）
# ----------------------------------------------------------------------
def test_metrics_token_fields_recorded(env, ws_events, monkeypatch):
    """方案 A：每条 LLM 记录落库 model + in/out token + cache_hit + hit_rate，
    产出记录另带 duration_ms。数据驱动前端思考流 token 行与会话指标块。"""
    db, CS, CA, CST, extras = env
    import creative.llm as llm

    usage_a = {"prompt_tokens": 120, "completion_tokens": 60,
               "prompt_tokens_details": {"cached_tokens": 48}}
    usage_b = {"prompt_tokens": 200, "completion_tokens": 90,
               "prompt_tokens_details": {"cached_tokens": 0}}
    seq = [
        {"content": "先确定主体视觉要素", "tool_calls": [_tool_call("旗袍")],
         "usage": usage_a, "model": "deepseek-test"},
        {"content": FINAL_JSON, "tool_calls": [],
         "usage": usage_b, "model": "deepseek-test"},
    ]
    n = {"i": 0}

    def fake_chat(messages, tools=None, **kw):
        r = dict(seq[min(n["i"], len(seq) - 1)])
        n["i"] += 1
        return r

    monkeypatch.setattr(llm, "chat", fake_chat)

    conn = db.get_conn()
    try:
        sid = CS.create_session(conn, title="指标")["session_id"]
    finally:
        conn.close()

    out = CA.start_creation(sid, mode="主题", input_data={"text": "旗袍雨夜"})
    assert "error" not in out, out

    conn = db.get_conn()
    try:
        s = CS.get_session(conn, sid)
    finally:
        conn.close()

    recs = s["records"]
    assert recs, "应有思考流记录"
    # 每条 LLM 类记录都应带 model（手册：每条带模型名，非空即可）
    for r in recs:
        if r["type"] in (CS.REC_THINK, CS.REC_OUTPUT, CS.REC_TOOL):
            assert r["model"], "记录须带模型名（非空），实际 %r" % r

    thinks = [r for r in recs if r["type"] == CS.REC_THINK]
    assert thinks, "应有 AI 思考记录"
    # 思考记录应带 chat() 透传的 message model（验证 usage/model 随 message 带回）
    assert thinks[0]["model"] == "deepseek-test", \
        "思考记录应带 message 透传的 model，实际 %r" % thinks[0]["model"]
    assert thinks[0]["in_tokens"] == 120 and thinks[0]["out_tokens"] == 60, thinks[0]
    assert thinks[0]["cache_hit_tokens"] == 48, thinks[0]
    assert abs(thinks[0]["hit_rate"] - 48.0 / 120) < 1e-6, thinks[0]

    out_rec = [r for r in recs if r["type"] == CS.REC_OUTPUT][0]
    assert out_rec["in_tokens"] == 200 and out_rec["out_tokens"] == 90, out_rec
    assert out_rec["cache_hit_tokens"] == 0, out_rec
    assert out_rec["hit_rate"] == 0, out_rec
    assert isinstance(out_rec["duration_ms"], int) and out_rec["duration_ms"] >= 0, \
        "产出须带耗时(ms，int)"


def test_add_record_token_columns_and_idempotent_alter(env):
    """creative_records 追加上 token 四列；ensure_session_tables 重复调用幂等。"""
    db, CS, CA, CST, extras = env
    conn = db.get_conn()
    try:
        CS.ensure_session_tables(conn)
        CS.ensure_session_tables(conn)  # 第二次必须不报错（重复 ALTER 幂等）
        sid = CS.create_session(conn, title="t")["session_id"]
        rec = CS.add_record(conn, sid, CS.REC_THINK, summary="x",
                            in_tokens=10, out_tokens=5, cache_hit_tokens=4)
        assert rec["in_tokens"] == 10 and rec["out_tokens"] == 5
        assert rec["cache_hit_tokens"] == 4
        assert abs(rec["hit_rate"] - 0.4) < 1e-6, "命中率须由 cache/in 计算"
        row = conn.execute(
            "SELECT in_tokens, out_tokens, cache_hit_tokens, hit_rate "
            "FROM creative_records WHERE record_id=?",
            (rec["record_id"],)).fetchone()
        assert row["in_tokens"] == 10 and row["cache_hit_tokens"] == 4
        assert abs(row["hit_rate"] - 0.4) < 1e-6
    finally:
        conn.close()


def test_usage_kw_maps_openai_usage(env):
    """_usage_kw 对齐 OpenAI usage 标准（含 prompt_tokens_details.cached_tokens）。"""
    db, CS, CA, CST, extras = env
    u = CA._usage_kw({
        "usage": {"prompt_tokens": 100, "completion_tokens": 30,
                  "prompt_tokens_details": {"cached_tokens": 25}},
        "model": "m"})
    assert u["in_tokens"] == 100 and u["out_tokens"] == 30 and u["cache_hit_tokens"] == 25
    assert CA._usage_kw({"usage": {}})["cache_hit_tokens"] == 0, "缺字段记 0"
    assert CA._usage_kw(None)["in_tokens"] == 0, "None 安全"
