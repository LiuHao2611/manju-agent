# -*- coding: utf-8 -*-
"""创意工坊·记忆与上下文工程（creative/memory.py）单元测试 —— M1 验收。

依据 docs/创意工坊_对话记忆与上下文工程_设计与改造手册.md §8 验收标准：
V2 压缩触发、V3 压缩幂等、V4 失败降级、V5 核心记忆跨会话、V6 pinned 笔记、
V7 user/assistant 严格交替。

覆盖：
1. 建表幂等（三表 + creative_sessions 补列）；
2. 核心记忆 CRUD / upsert 幂等 / token 预算裁剪（pinned 不丢）；
3. 笔记 CRUD + pinned 过滤；
4. tail_by_rounds 按"轮"对齐，保 user/assistant 交替；
5. 摘要读写往返；
6. maybe_compact：未超预算不动 / 超预算压缩 / 同轮幂等 / LLM 失败降级；
7. 召回索引与检索（含 FTS5 不可用时降级 LIKE）；
8. context_stats 统计。
"""
import os
import sys
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "memory_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "creative", "creative.memory", "creative.sessions"):
        sys.modules.pop(mod, None)
    db = importlib.import_module("db")
    db.init_db()
    mem = importlib.import_module("creative.memory")
    sess = importlib.import_module("creative.sessions")
    conn = db.get_conn()
    sess.ensure_session_tables(conn)
    mem.ensure_memory_tables(conn)
    try:
        yield db, mem, sess
    finally:
        try:
            conn.close()
        except Exception:
            pass
        sys.path.remove(SERVER)


def _new_session(sess, db, title="测试会话"):
    conn = db.get_conn()
    try:
        s = sess.create_session(conn, title=title)
        return s["session_id"]
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 1. 建表
# ----------------------------------------------------------------------
def test_tables_created_and_idempotent(env):
    db, mem, sess = env
    conn = db.get_conn()
    try:
        mem.ensure_memory_tables(conn)  # 二次调用必须幂等
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "creative_core_memory" in tables
        assert "creative_session_notes" in tables
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(creative_sessions)").fetchall()]
        for c in ("ctx_summary", "ctx_summary_until_round", "ctx_version",
                  "ctx_tokens_est", "compress_count"):
            assert c in cols
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 2. 核心记忆
# ----------------------------------------------------------------------
def test_core_memory_upsert_is_idempotent(env):
    db, mem, sess = env
    conn = db.get_conn()
    try:
        b1 = mem.upsert_core_block(conn, "user_profile", title="用户画像",
                                   content="喜欢电影感、冷色调")
        assert b1["content"] == "喜欢电影感、冷色调"
        b2 = mem.upsert_core_block(conn, "user_profile", content="喜欢电影感、暖色调")
        assert b2["block_id"] == b1["block_id"]
        assert b2["content"] == "喜欢电影感、暖色调"
        rows = conn.execute(
            "SELECT COUNT(*) c FROM creative_core_memory WHERE block_id='user_profile'").fetchone()
        assert rows["c"] == 1, "upsert 必须幂等，不能产生重复行"
    finally:
        conn.close()


def test_core_memory_delete_and_render_budget(env):
    db, mem, sess = env
    conn = db.get_conn()
    try:
        mem.upsert_core_block(conn, "pinned_one", title="常驻", content="必须保留的内容",
                              pinned=1)
        mem.upsert_core_block(conn, "big_one", title="很长", content="很长的设定" * 2000)
        rendered = mem.render_core_memory(conn, max_tokens=500)
        assert "必须保留的内容" in rendered, "pinned 块超预算也必须保留"
        assert mem.delete_core_block(conn, "big_one") is True
        assert mem.delete_core_block(conn, "big_one") is False, "重复删除应幂等返回 False"
        assert mem.get_core_block(conn, "big_one") is None
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 3. 笔记
# ----------------------------------------------------------------------
def test_notes_crud_and_pinned_filter(env, db_fixture=None):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        n1 = mem.add_note(conn, sid, "这条要常驻", round_no=2, pinned=1)
        mem.add_note(conn, sid, "普通笔记", round_no=2)
        assert len(mem.list_notes(conn, sid)) == 2
        pinned = mem.list_notes(conn, sid, pinned_only=True)
        assert len(pinned) == 1 and pinned[0]["note_id"] == n1
        assert mem.update_note(conn, n1, content="改过的常驻笔记") is True
        assert mem.list_notes(conn, sid, pinned_only=True)[0]["content"] == "改过的常驻笔记"
        assert mem.delete_note(conn, n1) is True
        assert mem.delete_note(conn, n1) is False
    finally:
        conn.close()


def test_add_note_rejects_empty(env):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        with pytest.raises(ValueError):
            mem.add_note(conn, sid, "   ")
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 4. 滑动窗口：按轮对齐 + 角色交替
# ----------------------------------------------------------------------
def test_tail_by_rounds_keeps_user_assistant_alternation(env):
    db, mem, sess = env
    msgs = [{"role": "system", "content": "SYS"}]
    for i in range(5):
        msgs.append({"role": "user", "content": "问%d" % i})
        msgs.append({"role": "assistant", "content": "答%d" % i})
    kept = mem.tail_by_rounds(msgs, 2)
    assert kept[0]["role"] == "system", "system 必须保留在首位"
    body = kept[1:]
    assert len(body) == 4, "保留最近 2 轮 = 4 条消息"
    for i in range(0, len(body), 2):
        assert body[i]["role"] == "user"
        assert body[i + 1]["role"] == "assistant"
    assert body[0]["content"] == "问3"


def test_est_tokens_reasonable(env):
    db, mem, sess = env
    assert mem.est_tokens("") == 0
    assert mem.est_tokens("中文") >= 3          # 2 字 ×1.5
    assert mem.est_tokens("hello world") > 0


# ----------------------------------------------------------------------
# 5. 摘要读写
# ----------------------------------------------------------------------
def test_summary_roundtrip(env):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        assert mem.get_summary(conn, sid) == ("", 0)
        mem._set_summary(conn, sid, "第一段摘要", until_round=3)
        text, until = mem.get_summary(conn, sid)
        assert text == "第一段摘要" and until == 3
        assert conn.execute(
            "SELECT compress_count c FROM creative_sessions WHERE session_id=?",
            (sid,)).fetchone()["c"] == 1
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 6. 压缩编排
# ----------------------------------------------------------------------
def _big_messages(n=6, filler=800):
    msgs = [{"role": "system", "content": "SYS"}]
    for i in range(n):
        msgs.append({"role": "user", "content": ("用户诉求%d " % i) + "填" * filler})
        msgs.append({"role": "assistant", "content": ("回答%d " % i) + "充" * filler})
    return msgs


def test_maybe_compact_noop_under_budget(env):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        msgs = [{"role": "user", "content": "短问题"},
                {"role": "assistant", "content": "短回答"}]
        kept, info = mem.maybe_compact(conn, sid, msgs, 1)
        assert kept == msgs
        assert info["compacted"] is False
    finally:
        conn.close()


def test_maybe_compact_summarizes_over_budget(env, monkeypatch):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        called = {}

        def fake_update_summary(conn_, sid_, old_text, prev, model=None):
            called["old_len"] = len(old_text)
            called["prev"] = prev
            return "压缩后的摘要"
        monkeypatch.setattr(mem, "update_summary", fake_update_summary)

        msgs = _big_messages()
        kept, info = mem.maybe_compact(conn, sid, msgs, 3, max_context_tokens=200)
        assert info["compacted"] is True
        assert info["dropped"] > 0
        assert "old_len" in called
        text, until = mem.get_summary(conn, sid)
        assert text == "压缩后的摘要" and until == 3
        assert len(kept) < len(msgs)
        assert kept[0]["role"] == "system"
    finally:
        conn.close()


def test_maybe_compact_triggers_before_overflow(env, monkeypatch):
    """「即将超过」即压缩：用量落在预算 85%~100%（尚未超）也必须触发压缩。

    对照：同样消息量把预警比调到 1.0（等价于"已超过才压"的旧行为）则不压，
    证明阈值确实生效，而不是"碰巧消息太多"。
    """
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        monkeypatch.setattr(mem, "update_summary",
                            lambda c, s, old, prev, model=None: "提前压缩摘要")

        budget = 1000
        body = "填" * 70
        msgs = [{"role": "system", "content": "SYS"}]
        for i in range(4):      # 4 轮：保留最近 3 轮后仍有 1 轮可压缩
            msgs.append({"role": "user", "content": "第%d轮 " % (i + 1) + body})
            msgs.append({"role": "assistant", "content": "答%d " % (i + 1) + body})
        total = sum(mem.est_tokens(m.get("content", "")) for m in msgs)
        assert budget * 0.85 < total <= budget, (
            "构造失败：用量应落在预警区间，实际 %d / 预算 %d" % (total, budget))

        kept, info = mem.maybe_compact(conn, sid, msgs, 4, max_context_tokens=budget)
        assert info["compacted"] is True, "达到 85% 预警线必须提前压缩（未超预算也要压）"
        assert info["dropped"] > 0
        text, _ = mem.get_summary(conn, sid)
        assert text == "提前压缩摘要"

        # 对照组：预警比 1.0（旧行为：超过才压）→ 同样消息量不压
        sid2 = _new_session(sess, db)
        kept2, info2 = mem.maybe_compact(conn, sid2, msgs, 4,
                                         max_context_tokens=budget, warn_ratio=1.0)
        assert info2["compacted"] is False, "对照组：阈值 100% 时未超预算不应压缩"
        assert kept2 == msgs
    finally:
        conn.close()


def test_maybe_compact_idempotent_same_round(env, monkeypatch):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        calls = {"n": 0}

        def fake_update_summary(conn_, sid_, old_text, prev, model=None):
            calls["n"] += 1
            return "摘要v%d" % calls["n"]
        monkeypatch.setattr(mem, "update_summary", fake_update_summary)

        msgs = _big_messages()
        mem.maybe_compact(conn, sid, msgs, 5, max_context_tokens=200)
        assert calls["n"] == 1
        # 同轮次再次压缩：命中幂等位点，不应再调 LLM
        kept2, info2 = mem.maybe_compact(conn, sid, msgs, 5, max_context_tokens=200)
        assert calls["n"] == 1, "同一 round_no 重复压缩必须幂等"
        assert info2["compacted"] is False
        assert "幂等" in (info2.get("reason") or "")
    finally:
        conn.close()


def test_maybe_compact_falls_back_when_llm_fails(env, monkeypatch):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        def boom(conn_, sid_, old_text, prev, model=None):
            raise RuntimeError("模型 429")
        monkeypatch.setattr(mem, "update_summary", boom)

        msgs = _big_messages()
        kept, info = mem.maybe_compact(conn, sid, msgs, 2, max_context_tokens=200)
        assert info["compacted"] is False
        assert "降级" in (info.get("reason") or "")
        assert len(kept) < len(msgs), "失败时应降级为窗口截断而不是原样返回"
        assert kept[0]["role"] == "system"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 7. 召回
# ----------------------------------------------------------------------
def test_recall_index_and_search(env):
    """中文召回：≥3 字走 trigram，2 字短查询也必须能靠 LIKE 召回。

    【实测基线 · sqlite 3.53.1】unicode61 把整段中文当成一个 token（查不到子串），
    trigram 需查询 ≥3 字符。故 2 字查询必须走 LIKE 兜底，这里两条路径都断言。
    """
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        mem.index_record(conn, sid, 1, "cr_1", "思考", "雨夜霓虹街头，冷色调电影感画面")
        mem.index_record(conn, sid, 2, "cr_2", "工具", "查词：赛博朋克")
        # 3 字查询 → trigram 路径
        hits3 = mem.recall(conn, sid, "冷色调", top_k=5)
        assert hits3, "3 字中文查询应召回命中"
        assert any("冷色调" in (h.get("snippet") or "") for h in hits3)
        # 2 字查询 → trigram 无法命中，必须降级 LIKE 仍召回
        hits2 = mem.recall(conn, sid, "霓虹", top_k=5)
        assert hits2, "2 字中文查询必须靠 LIKE 兜底召回（trigram 不支持 <3 字）"
        assert mem.recall(conn, sid, "") == [], "空查询返回空列表"
    finally:
        conn.close()


def test_recall_falls_back_to_like_when_fts_broken(env, monkeypatch):
    """FTS 分支被禁用时（_fts_query 返回空）必须仍能召回。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        mem.index_record(conn, sid, 1, "cr_1", "思考", "古风庭院，落雪")
        monkeypatch.setattr(mem, "_fts_query", lambda q: "")  # 强制跳过 FTS
        hits = mem.recall(conn, sid, "落雪")
        assert hits, "FTS 不可用时必须降级为 LIKE 子串检索"
        assert "落雪" in (hits[0].get("snippet") or "")
    finally:
        conn.close()


# ----------------------------------------------------------------------
# M2 验收：V1 主题不丢 / V5 核心记忆跨会话 / V6 笔记注入 / 注入块可剥离
# ----------------------------------------------------------------------
TOPIC = "雨夜霓虹赛博街头"


def _twenty_rounds():
    """构造 20 轮历史，第 1 轮埋入主题标记。"""
    msgs = [{"role": "system", "content": "SYS"}]
    for i in range(20):
        u = ("主题：%s（第1轮设定）" % TOPIC) if i == 0 else ("第%d轮追问" % (i + 1))
        msgs.append({"role": "user", "content": u + " " + "填" * 400})
        msgs.append({"role": "assistant", "content": "第%d轮产出 " % (i + 1) + "充" * 400})
    return msgs


def test_v1_topic_survives_compaction(env, monkeypatch):
    """V1：20 轮后，第 1 轮的主题必须仍在上下文中（经摘要保留）。

    同时对照旧行为：仅保留最近 3 轮（原 _trim_ctx 等价）会丢失主题，
    证明本次改造确实根治了"多轮失忆"。
    """
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        msgs = _twenty_rounds()

        # 模拟真实摘要器：保留关键事实（主题/设定），丢弃过程细节
        def fake_summarizer(conn_, sid_, old_text, prev, model=None):
            keep = TOPIC if TOPIC in old_text else "（主题未提及）"
            return "历史摘要：核心主题为%s；已产出 19 版画面方案。" % keep
        monkeypatch.setattr(mem, "update_summary", fake_summarizer)

        # 对照：旧路径（只留最近 3 轮）会丢主题
        old_way = " ".join(m.get("content", "") for m in mem.tail_by_rounds(msgs, 3))
        assert TOPIC not in old_way, "对照组：旧窗口截断本就应丢失第 1 轮主题"

        kept, info = mem.maybe_compact(conn, sid, msgs, 20, max_context_tokens=200)
        assert info["compacted"] is True

        hist = mem.strip_memory_blocks(kept)
        hist_body = hist[1:] if hist and hist[0].get("role") == "system" else hist
        final = mem.build_messages(conn, sid, "SYS", hist_body, "继续深化",
                                   max_context_tokens=2000)
        joined = " ".join(m.get("content", "") for m in final)
        assert TOPIC in joined, "压缩后主题必须仍在上下文中（经摘要保留）"
    finally:
        conn.close()


def test_v5_v6_core_memory_and_pinned_note_injected(env):
    """V5 核心记忆跨会话注入 + V6 pinned 笔记注入 + 注入块可被剥离。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        mem.upsert_core_block(conn, "user_profile", title="用户画像",
                              content="核心记忆标记：偏好冷色调电影感")
        mem.add_note(conn, sid, "笔记标记：主角左眼有疤", pinned=1)
        mem.add_note(conn, sid, "未置顶笔记不应进入上下文", pinned=0)

        final = mem.build_messages(conn, sid, "SYS", [], "画一个主角")
        joined = " ".join(m.get("content", "") for m in final)
        assert "核心记忆标记" in joined, "核心记忆必须注入（跨会话）"
        assert "笔记标记" in joined, "pinned 笔记必须注入"
        assert "未置顶笔记" not in joined, "非 pinned 笔记不应进入上下文"

        # 注入块带 _mem 标记，回存前可剥离（防每轮重复叠加）
        stripped = mem.strip_memory_blocks(final)
        stripped_join = " ".join(m.get("content", "") for m in stripped)
        assert "核心记忆标记" not in stripped_join
        assert "笔记标记" not in stripped_join
        assert stripped[0]["role"] == "system" and stripped[0]["content"] == "SYS"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 8. 上下文仪表
# ----------------------------------------------------------------------
def test_context_stats(env):
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        mem.upsert_core_block(conn, "user_profile", title="画像", content="偏好电影感")
        mem.add_note(conn, sid, "笔记一条", pinned=1)
        msgs = [{"role": "user", "content": "问题"}, {"role": "assistant", "content": "回答"}]
        st = mem.context_stats(conn, sid, msgs)
        assert st["session_id"] == sid
        assert st["messages"] == 2
        assert st["tokens_est"] > 0
        assert st["core_blocks"] >= 1
        assert st["notes"] == 1
    finally:
        conn.close()


def test_context_stats_budget_fields(env):
    """上下文仪表需返回预算派生字段，供前端画使用指示器（已用/预算/剩余/百分比）。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        budget = 1000
        # 一半预算：约 500 token → 中文按 1 字≈1.5 token，需 ~333 字
        half = "字" * 333
        st = mem.context_stats(conn, sid,
                               [{"role": "user", "content": half}],
                               max_context_tokens=budget)
        assert st["max_context_tokens"] == budget
        used = st["tokens_est"]
        assert used > 0
        assert st["remaining"] == max(0, budget - used)
        assert abs(st["used_pct"] - round(used * 100.0 / budget, 1)) < 1e-6
        assert 0 < st["used_pct"] < 100

        # 超预算：remaining 归零不为负，used_pct 上限 100
        over = "字" * 1000
        st2 = mem.context_stats(conn, sid,
                                [{"role": "user", "content": over}],
                                max_context_tokens=budget)
        assert st2["remaining"] == 0
        assert st2["used_pct"] == 100.0     # 封顶，进度条不画出界
        assert st2["overflow"] > 0          # 真实溢出量保留，便于排障

        # 不传预算 → 用默认 DEFAULT_MAX_CTX，且字段必存在（前端直接读）
        st3 = mem.context_stats(conn, sid, [{"role": "user", "content": "短"}])
        assert st3["max_context_tokens"] == mem.DEFAULT_MAX_CTX
        assert st3["remaining"] >= 0 and st3["used_pct"] >= 0
    finally:
        conn.close()


# ----------------------------------------------------------------------
# M6 验收：§6.2 思考流「上下文压缩🗜」「记忆更新💡」两类节点
# ----------------------------------------------------------------------
def test_compact_event_creates_node(env):
    """压缩事件必须在思考流落「🗜 上下文压缩」节点 + 决策记录（手册 §6.2 / P1-3）。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        mem._log_compact_event(conn, sid, 3, 5, 20)  # round_no, dropped, summary_len
        node = conn.execute(
            "SELECT node_type, title, content_snapshot FROM creative_nodes "
            "WHERE session_id=? AND node_type='上下文压缩'", (sid,)).fetchone()
        assert node, "必须落「上下文压缩」画布节点"
        assert node["title"] == "🗜 上下文压缩"
        assert '"dropped": 5' in (node["content_snapshot"] or ""), "节点快照应含 dropped 字段"
        rec = conn.execute(
            "SELECT summary FROM creative_records WHERE session_id=? AND summary LIKE '🗜%'",
            (sid,)).fetchone()
        assert rec and "已压缩 5 条" in rec["summary"], "应落「已压缩 5 条」决策记录"
    finally:
        conn.close()


def test_memory_update_event_creates_node(env):
    """自动提炼写入核心记忆后必须落「💡 记忆更新」节点（手册 §6.2）。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        facts = [{"title": "风格", "content": "冷色调电影感"},
                 {"title": "禁忌", "content": "禁止过度血腥"}]
        mem._log_memory_update_event(conn, sid, facts)
        node = conn.execute(
            "SELECT node_type, title, content_snapshot FROM creative_nodes "
            "WHERE session_id=? AND node_type='记忆更新'", (sid,)).fetchone()
        assert node, "必须落「记忆更新」画布节点"
        assert node["title"] == "💡 记忆更新"
        snap = node["content_snapshot"] or ""
        assert '"count": 2' in snap, "节点快照应含 facts 计数"
        assert "冷色调电影感" in snap
        rec = conn.execute(
            "SELECT summary FROM creative_records WHERE session_id=? AND summary LIKE '💡%'",
            (sid,)).fetchone()
        assert rec and "2 条核心记忆" in rec["summary"], "应落「自动提炼写入 2 条核心记忆」记录"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# M6 笔记自动提炼（auto_extract_notes，区别于核心记忆的会话级沉淀）
# ----------------------------------------------------------------------
def _seed_records(conn, sid, texts):
    for i, t in enumerate(texts):
        conn.execute(
            "INSERT INTO creative_records (record_id, session_id, node_id, type, "
            "summary, full_text) VALUES (?,?, '', '用户', 'u', ?)",
            ("rr_%d" % i, sid, t))
    conn.commit()


def test_auto_extract_notes_writes_auto_source(env, monkeypatch):
    """auto_extract_notes 应把要点写入「笔记」且 source='auto'，并区分手动笔记。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        _seed_records(conn, sid, ["用户要求冷色调电影感，拒绝赛博朋克"])
        import creative.llm as llm

        def fake_chat(messages, tools=None, **kw):
            return {"content": "风格偏好 | 冷色调电影感，拒绝赛博朋克\n关键决策 | 主角左眼有疤"}
        monkeypatch.setattr(llm, "chat", fake_chat)

        n = mem.auto_extract_notes(conn, sid)
        assert n == 2, n
        notes = mem.list_notes(conn, sid)
        assert len(notes) == 2
        assert all(d["source"] == "auto" for d in notes), notes
        # 手动笔记互不干扰
        mem.add_note(conn, sid, "手动笔记", source="manual")
        assert len(mem.list_notes(conn, sid)) == 3
    finally:
        conn.close()


def test_auto_extract_notes_idempotent_replace(env, monkeypatch):
    """多次终态（中断后重开）重新提取时，旧 auto 笔记应被替换而非无限叠加；手动笔记保留。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        _seed_records(conn, sid, ["用户要求暖色调"])
        import creative.llm as llm
        states = ["风格 | 暖色调A\n决策 | 方案A", "风格 | 暖色调B\n决策 | 方案B\n待办 | 修改B"]
        seq = {"i": 0}

        def fake_chat(messages, tools=None, **kw):
            return {"content": states[seq["i"]]}
        monkeypatch.setattr(llm, "chat", fake_chat)

        assert mem.auto_extract_notes(conn, sid) == 2
        mem.add_note(conn, sid, "手动", source="manual")
        seq["i"] = 1
        assert mem.auto_extract_notes(conn, sid) == 3

        notes = mem.list_notes(conn, sid)
        auto = [d for d in notes if d["source"] == "auto"]
        manual = [d for d in notes if d["source"] == "manual"]
        assert len(auto) == 3, "旧 auto 笔记应被清空后重写，不能叠加"
        assert len(manual) == 1, "手动笔记不能被清掉"
        joined = " ".join(d["content"] for d in auto)
        assert "暖色调B" in joined and "暖色调A" not in joined, joined
    finally:
        conn.close()


def test_auto_extract_notes_no_content_skips(env, monkeypatch):
    """模型回「无」时跳过且不写笔记，也不清空已有 auto 笔记（保留上次结果）。"""
    db, mem, sess = env
    sid = _new_session(sess, db)
    conn = db.get_conn()
    try:
        _seed_records(conn, sid, ["寒暄"])
        import creative.llm as llm

        def fake_chat(messages, tools=None, **kw):
            return {"content": "无"}
        monkeypatch.setattr(llm, "chat", fake_chat)

        assert mem.auto_extract_notes(conn, sid) == 0
        assert mem.list_notes(conn, sid) == []
    finally:
        conn.close()


def test_note_source_column_exists(env):
    """creative_session_notes 必须含 source 列（建表 + 老库 ALTER 兼容）。"""
    db, mem, sess = env
    conn = db.get_conn()
    try:
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(creative_session_notes)").fetchall()]
        assert "source" in cols, "notes 表缺 source 列"
    finally:
        conn.close()
