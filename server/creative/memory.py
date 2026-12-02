# -*- coding: utf-8 -*-
"""创意工坊·记忆与上下文工程（2026-09-10 新增）。

依据：`docs/创意工坊_对话记忆与上下文工程_设计与改造手册.md`

架构（五层记忆，借鉴 Letta/MemGPT 分层骨架 + 滑动窗口/摘要工程实现）：
    L0 System Prompt   —— 常驻，不参与压缩
    L1 Core Memory     —— 核心永久记忆（跨会话，creative_core_memory）
    L2 Summary         —— 滚动摘要（会话内，压缩产物）
    L3 Sliding Window  —— 最近 N 轮原始对话（按"轮"对齐）
    L4 Recall / Notes  —— FTS5 按需召回 + 用户笔记

设计约束（项目铁律）：
  · CLOSE-02 禁止静默吞异常：压缩失败必须降级 + 记日志，不阻断创作（REDUN-01）。
  · CLOSE-03 写操作幂等：upsert 按 block_id；压缩按 summary_until_round 位点。
  · LOG-01/03 结构化日志：入口/出口/catch 打点。
  · 离线优先：不引入向量库/embedding，召回用 SQLite FTS5（不可用时降级 LIKE）。

本模块只依赖 conn（由调用方传入），不自己开连接，便于单测与事务复用。
"""
import json
import logging
import time
import uuid

logger = logging.getLogger("creative.memory")

# ----------------------------------------------------------------------
# 常量（阈值可由 settings 覆盖，见 load_memory_settings）
# ----------------------------------------------------------------------
DEFAULT_MAX_CTX = 24000        # 上下文 token 预算
COMPACT_WARN_RATIO = 0.85      # 达到预算 85% 即提前压缩（"即将超过"而非"已超过"）
KEEP_RECENT_ROUNDS = 3         # 压缩后保留的最近原始轮数
CORE_MAX_TOKENS = 2000         # 核心记忆上限（Letta 经验值）
SUMMARY_MAX_CHARS = 6000       # 单次喂给摘要器的原文上限
NOTE_MAX_CHARS = 2000
RECALL_TOP_K = 5

#: 核心记忆内置块（scope='global'）
BUILTIN_BLOCKS = [
    ("user_profile", "用户画像", "用户的身份、偏好、常用风格（跨会话常驻）"),
    ("project_setting", "项目设定", "世界观、已定人物/场景设定、连续性约束"),
    ("style_guard", "风格禁忌", "明确不要出现的内容/风格/元素"),
]


def _uid(prefix):
    return "%s_%s" % (prefix, uuid.uuid4().hex[:16])


# ----------------------------------------------------------------------
# 建表（幂等）
# ----------------------------------------------------------------------
def ensure_memory_tables(conn):
    """建记忆三表 + 给 creative_sessions 补列。全部幂等，对既有库无创。"""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_core_memory (
             block_id     TEXT PRIMARY KEY,
             title        TEXT NOT NULL,
             content      TEXT NOT NULL DEFAULT '',
             scope        TEXT NOT NULL DEFAULT 'global',
             pinned       INTEGER NOT NULL DEFAULT 0,
             source       TEXT NOT NULL DEFAULT 'manual',
             updated_at   INTEGER NOT NULL,
             updated_by   TEXT DEFAULT ''
        )""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_core_mem_scope ON creative_core_memory(scope)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_session_notes (
             note_id      TEXT PRIMARY KEY,
             session_id   TEXT NOT NULL,
             round_no     INTEGER DEFAULT 0,
             record_id    TEXT DEFAULT '',
             content      TEXT NOT NULL,
             pinned       INTEGER NOT NULL DEFAULT 0,
             source       TEXT NOT NULL DEFAULT 'manual',
             created_at   INTEGER NOT NULL,
             updated_at   INTEGER NOT NULL
        )""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_notes_session ON creative_session_notes(session_id, round_no)")
    # 老库补列（source 区分 自动/手动 笔记；默认 manual 不影响既有数据）
    _add_col_if_missing(conn, "creative_session_notes", "source", "TEXT")

    # FTS5 召回索引（加速用；不可用时降级 LIKE，见 recall）
    # 【2026-09-10 实测 sqlite 3.53.1】分词器实测结论：
    #   · unicode61 把整段中文当成**一个 token** → 中文子串检索全部落空（"霓虹" 查不到），不可用；
    #   · trigram 支持 CJK 子串，但**查询词必须 ≥3 字符**（"冷色调"命中，"霓虹"落空）；
    #   → 故：优先建 trigram 表（仅当查询 ≥3 字时用），短查询与兜底一律走 LIKE 子串。
    try:
        conn.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS creative_recall_fts
               USING fts5(session_id, round_no, record_id, type, content,
                          tokenize='trigram')""")
    except Exception as e:
        logger.warning("[memory] fts5(trigram) unavailable, try unicode61: %s", e)
        try:
            conn.execute(
                """CREATE VIRTUAL TABLE IF NOT EXISTS creative_recall_fts
                   USING fts5(session_id, round_no, record_id, type, content,
                              tokenize='unicode61')""")
        except Exception as e2:
            logger.warning("[memory] fts5 unavailable, recall will use LIKE only: %s", e2)

    for col, ctype in (("ctx_summary", "TEXT"),
                       ("ctx_summary_until_round", "INTEGER"),
                       ("ctx_version", "INTEGER"),
                       ("ctx_tokens_est", "INTEGER"),
                       ("compress_count", "INTEGER")):
        _add_col_if_missing(conn, "creative_sessions", col, ctype)
    conn.commit()


def _add_col_if_missing(conn, table, col, ctype):
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table).fetchall()]
        if col not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ctype))
    except Exception as e:
        logger.warning("[memory] add col failed %s.%s: %s", table, col, e)


# ----------------------------------------------------------------------
# token 估算（轻量，无 tiktoken 依赖）
# ----------------------------------------------------------------------
def est_tokens(text):
    """估算 token：中文按 1 字≈1.5 token，其余按 4 字符≈1 token。"""
    if not text:
        return 0
    cn = sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')
    other = len(text) - cn
    return int(cn * 1.5 + other / 4) + 4


# ----------------------------------------------------------------------
# L1 核心永久记忆（跨会话）
# ----------------------------------------------------------------------
def list_core_blocks(conn, scope="global"):
    """列出核心记忆块（指定 scope + global 的并集，去重）。"""
    try:
        rows = conn.execute(
            "SELECT * FROM creative_core_memory WHERE scope=? OR scope='global' "
            "ORDER BY pinned DESC, updated_at DESC", (scope,)).fetchall()
    except Exception as e:
        logger.warning("[memory] list_core_blocks failed: %s", e)
        return []
    seen, out = set(), []
    for r in rows:
        d = dict(r)
        if d["block_id"] in seen:
            continue
        seen.add(d["block_id"])
        out.append(d)
    return out


def upsert_core_block(conn, block_id, title=None, content=None, scope="global",
                      pinned=None, source=None, updated_by="user"):
    """新增/更新核心记忆块（幂等：同 block_id 覆盖）。返回 block dict。"""
    block_id = (block_id or "").strip()
    if not block_id:
        raise ValueError("block_id 不能为空")
    now = int(time.time())
    row = conn.execute(
        "SELECT * FROM creative_core_memory WHERE block_id=?", (block_id,)).fetchone()
    if row:
        cur = dict(row)
        new_title = cur["title"] if title is None else (title or "")[:80]
        new_content = cur["content"] if content is None else (content or "")[:8000]
        new_pinned = cur["pinned"] if pinned is None else (1 if pinned else 0)
        new_source = cur["source"] if source is None else (source or "manual")[:32]
        conn.execute(
            "UPDATE creative_core_memory SET title=?, content=?, pinned=?, source=?, "
            "updated_at=?, updated_by=? WHERE block_id=?",
            (new_title, new_content, new_pinned, new_source, now,
             (updated_by or "user")[:32], block_id))
    else:
        new_title = (title or block_id)[:80]
        new_content = (content or "")[:8000]
        new_pinned = 1 if pinned else 0
        new_source = (source or "manual")[:32]
        conn.execute(
            "INSERT INTO creative_core_memory (block_id, title, content, scope, "
            "pinned, source, updated_at, updated_by) VALUES (?,?,?,?,?,?,?,?)",
            (block_id, new_title, new_content, (scope or "global")[:64],
             new_pinned, new_source, now, (updated_by or "user")[:32]))
    conn.commit()
    logger.info("[memory] core block upsert block_id=%s len=%d by=%s",
                block_id, len(content or ""), updated_by)
    return get_core_block(conn, block_id)


def get_core_block(conn, block_id):
    row = conn.execute(
        "SELECT * FROM creative_core_memory WHERE block_id=?", (block_id,)).fetchone()
    return dict(row) if row else None


def delete_core_block(conn, block_id):
    """删除核心记忆块。返回是否删到（幂等）。"""
    cur = conn.execute(
        "DELETE FROM creative_core_memory WHERE block_id=?", (block_id,))
    conn.commit()
    deleted = (cur.rowcount or 0) > 0
    logger.info("[memory] core block delete block_id=%s deleted=%s", block_id, deleted)
    return deleted


def render_core_memory(conn, scope="global", max_tokens=CORE_MAX_TOKENS):
    """把核心记忆渲染成 system 片段（超预算时按 updated_at 丢弃非 pinned 块）。"""
    blocks = list_core_blocks(conn, scope)
    if not blocks:
        return ""
    pinned = [b for b in blocks if b.get("pinned")]
    others = [b for b in blocks if not b.get("pinned")]
    chosen, used = [], 0
    for b in pinned + others:
        t = est_tokens(b.get("content") or "")
        if used + t > max_tokens and not b.get("pinned"):
            continue
        chosen.append(b)
        used += t
    if not chosen:
        return ""
    parts = ["### %s\n%s" % (b.get("title") or b["block_id"], b.get("content") or "")
             for b in chosen]
    return "\n\n".join(parts)


# ----------------------------------------------------------------------
# L2 滚动摘要
# ----------------------------------------------------------------------
SUMMARY_SYSTEM = """你是会话摘要器。请把「历史摘要」与「新增对话」合并为一段新的精简摘要。
要求：
1) 只保留：用户的核心诉求、已确定的设定（人物/场景/风格/禁忌）、已产出的结论、待办与未决问题；
2) 丢弃：寒暄、重复的追问、工具调用细节、已作废的尝试；
3) 用中文，条目化，不超过 800 字；不要编造原文没有的信息。"""


def get_summary(conn, session_id):
    """返回 (summary, summary_until_round)。缺列/无记录返回 ('', 0)。"""
    try:
        row = conn.execute(
            "SELECT ctx_summary, ctx_summary_until_round FROM creative_sessions "
            "WHERE session_id=?", (session_id,)).fetchone()
        if not row:
            return "", 0
        d = dict(row)
        return (d.get("ctx_summary") or ""), int(d.get("ctx_summary_until_round") or 0)
    except Exception as e:
        logger.warning("[memory] get_summary failed (cols missing?): %s", e)
        return "", 0


def update_summary(conn, session_id, old_rounds_text, prev_summary, model=None):
    """增量更新会话摘要（调 LLM）。返回新摘要。失败抛异常，由调用方降级。"""
    from creative.llm import chat
    user = ("历史摘要：\n%s\n\n新增对话：\n%s\n\n请输出合并后的新摘要："
            % ((prev_summary or "（无）"), (old_rounds_text or "")[:SUMMARY_MAX_CHARS]))
    msg = chat([{"role": "system", "content": SUMMARY_SYSTEM},
                {"role": "user", "content": user}],
               temperature=0.2, max_tokens=1200, model=model)
    if not msg or not (msg.get("content") or "").strip():
        raise RuntimeError("摘要生成失败：模型无返回")
    new_summary = msg["content"].strip()
    _set_summary(conn, session_id, new_summary)
    return new_summary


def _set_summary(conn, session_id, text, until_round=None):
    now_round = until_round
    try:
        if now_round is None:
            conn.execute(
                "UPDATE creative_sessions SET ctx_summary=?, "
                "compress_count=COALESCE(compress_count,0)+1 WHERE session_id=?",
                (text, session_id))
        else:
            conn.execute(
                "UPDATE creative_sessions SET ctx_summary=?, ctx_summary_until_round=?, "
                "compress_count=COALESCE(compress_count,0)+1 WHERE session_id=?",
                (text, int(now_round), session_id))
        conn.commit()
    except Exception as e:
        logger.warning("[memory] set summary failed: %s", e)
        raise
    logger.info("[memory] summary updated session=%s len=%d", session_id, len(text))


# ----------------------------------------------------------------------
# L4 笔记
# ----------------------------------------------------------------------
def list_notes(conn, session_id, pinned_only=False):
    try:
        if pinned_only:
            rows = conn.execute(
                "SELECT * FROM creative_session_notes WHERE session_id=? AND pinned=1 "
                "ORDER BY updated_at DESC", (session_id,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM creative_session_notes WHERE session_id=? "
                "ORDER BY pinned DESC, updated_at DESC", (session_id,)).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning("[memory] list_notes failed: %s", e)
        return []


def add_note(conn, session_id, content, round_no=0, record_id="", pinned=0,
             source="manual"):
    content = (content or "").strip()
    if not content:
        raise ValueError("笔记内容不能为空")
    nid = _uid("cn")
    now = int(time.time())
    conn.execute(
        "INSERT INTO creative_session_notes (note_id, session_id, round_no, record_id, "
        "content, pinned, source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (nid, session_id, int(round_no or 0), (record_id or "")[:64],
         content[:NOTE_MAX_CHARS], 1 if pinned else 0, (source or "manual")[:16],
         now, now))
    conn.commit()
    logger.info("[memory] note added session=%s note=%s pinned=%s source=%s",
                session_id, nid, pinned, source)
    return nid


def update_note(conn, note_id, content=None, pinned=None):
    sets, vals = [], []
    if content is not None:
        sets.append("content=?")
        vals.append((content or "").strip()[:NOTE_MAX_CHARS])
    if pinned is not None:
        sets.append("pinned=?")
        vals.append(1 if pinned else 0)
    if not sets:
        return False
    sets.append("updated_at=?")
    vals.append(int(time.time()))
    vals.append(note_id)
    cur = conn.execute(
        "UPDATE creative_session_notes SET %s WHERE note_id=?" % ",".join(sets), vals)
    conn.commit()
    return (cur.rowcount or 0) > 0


def delete_note(conn, note_id):
    cur = conn.execute(
        "DELETE FROM creative_session_notes WHERE note_id=?", (note_id,))
    conn.commit()
    return (cur.rowcount or 0) > 0


# ----------------------------------------------------------------------
# L4 召回（FTS5，不可用时降级 LIKE）
# ----------------------------------------------------------------------
def index_record(conn, session_id, round_no, record_id, type_, content):
    """把一条记录写入召回索引（失败不阻断）。"""
    text = (content or "")[:2000]
    if not text.strip():
        return
    try:
        conn.execute(
            "INSERT INTO creative_recall_fts (session_id, round_no, record_id, type, content) "
            "VALUES (?,?,?,?,?)",
            (session_id, int(round_no or 0), (record_id or "")[:64], (type_ or "")[:20], text))
        conn.commit()
    except Exception as e:
        logger.warning("[memory] index_record failed (fts missing?): %s", e)


#: trigram 分词器的最小查询长度（实测 <3 字符无法命中）
FTS_MIN_QUERY_LEN = 3


def _fts_query(query):
    """把用户输入转成 FTS5 查询串；不满足条件返回 ''（走 LIKE 兜底）。

    实测约束：unicode61 中文整段成 token（不可用）；trigram 需 ≥3 字符。
    故仅在「去空格后长度 ≥3」时启用 FTS，短查询交由 LIKE 子串检索。
    """
    q = (query or "").strip()
    if len(q) < FTS_MIN_QUERY_LEN:
        return ""
    # trigram 不支持引号短语语法，直接给词；多词用 AND 连接
    toks = [t for t in q.split() if t][:6]
    if not toks:
        return ""
    return " AND ".join(t.replace('"', "") for t in toks)


def _like_recall(conn, session_id, query, top_k):
    """LIKE 子串召回（中文可用、任意长度，兜底与短查询主路径）。"""
    like = "%" + (query or "").strip()[:40] + "%"
    try:
        rows = conn.execute(
            "SELECT record_id, round_no, type, substr(content,1,200) AS snippet "
            "FROM creative_recall_fts WHERE session_id=? AND content LIKE ? "
            "ORDER BY rowid DESC LIMIT ?", (session_id, like, top_k)).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning("[memory] like recall failed: %s", e)
        return []


def recall(conn, session_id, query, top_k=RECALL_TOP_K):
    """按关键词召回历史片段。

    策略（实测驱动，REDUN-01 多级降级）：
      1) 查询 ≥3 字符 → 先试 FTS5 trigram（有排序 rank）；
      2) FTS 不可用/无命中/抛错 → LIKE 子串兜底（中文任意长度均可用）。
    """
    if not (query or "").strip():
        return []
    q = _fts_query(query)
    if q:
        try:
            rows = conn.execute(
                "SELECT record_id, round_no, type, "
                "       snippet(creative_recall_fts, 4, '【', '】', '…', 12) AS snippet "
                "FROM creative_recall_fts WHERE creative_recall_fts MATCH ? AND session_id=? "
                "ORDER BY rank LIMIT ?", (q, session_id, top_k)).fetchall()
            hits = [dict(r) for r in rows]
            if hits:
                return hits
            logger.info("[memory] fts no hit, fallback LIKE q=%s", query[:20])
        except Exception as e:
            logger.warning("[memory] fts match failed, fallback LIKE: %s", e)
    return _like_recall(conn, session_id, query, top_k)


# ----------------------------------------------------------------------
# L3 滑动窗口：按"轮"对齐（保 user/assistant 交替）
# ----------------------------------------------------------------------
def _rounds_of(messages):
    """按 user 消息切分轮次，返回每轮的起止下标列表。"""
    rounds, start = [], None
    for i, m in enumerate(messages):
        if m.get("role") == "user" and start is None:
            start = i
        elif m.get("role") == "assistant" and start is not None:
            rounds.append((start, i))
            start = None
    if start is not None:
        rounds.append((start, len(messages) - 1))
    return rounds


def tail_by_rounds(messages, keep_rounds):
    """保留最近 keep_rounds 轮（system 首条不参与，永远保留）。"""
    msgs = list(messages or [])
    if not msgs:
        return []
    head, rest = [], msgs
    if msgs[0].get("role") == "system":
        head, rest = [msgs[0]], msgs[1:]
    rounds = _rounds_of(rest)
    if not rounds or keep_rounds <= 0:
        return head
    keep = rounds[-keep_rounds:]
    start = keep[0][0]
    return head + rest[start:]


# ----------------------------------------------------------------------
# 上下文组装（唯一入口）
# ----------------------------------------------------------------------
#: 注入块的标记键（回存 ctx 前用 strip_memory_blocks 剔除，避免下一轮重复注入）
MEM_TAG = "_mem"


def strip_memory_blocks(messages):
    """剔除本模块注入的 system 块（core/notes/summary/recall），保留原始对话。

    用于把「组装后的 prompt」还原为「可持久化的原始会话」，防止每轮重复叠加
    核心记忆/摘要导致 ctx_json 膨胀与 token 翻倍。
    """
    return [m for m in (messages or []) if not m.get(MEM_TAG)]


def build_messages(conn, session_id, system_prompt, recent_messages, user_text,
                   model=None, max_context_tokens=DEFAULT_MAX_CTX,
                   keep_recent_rounds=KEEP_RECENT_ROUNDS, role_id=None,
                   recall_query=None):
    """按稳定顺序组装上下文（稳定前缀利于 prompt 缓存命中）：

        System + Core + Notes(pinned) + Summary + [Recall] + 最近N轮 + 本轮User

    注入的 system 块统一带 `_mem: True` 标记，便于 strip_memory_blocks 剥离。
    """
    msgs = [{"role": "system", "content": system_prompt or ""}]

    core = render_core_memory(conn, scope=(("role:%s" % role_id) if role_id else "global"))
    if core:
        msgs.append({"role": "system",
                     "content": "<core_memory>\n%s\n</core_memory>" % core,
                     MEM_TAG: True})

    try:
        pinned_notes = list_notes(conn, session_id, pinned_only=True)
    except Exception:
        pinned_notes = []
    if pinned_notes:
        body = "\n".join("- " + (n.get("content") or "") for n in pinned_notes)
        msgs.append({"role": "system", "content": "<notes>\n%s\n</notes>" % body,
                     MEM_TAG: True})

    summary, _ = get_summary(conn, session_id)
    if summary:
        msgs.append({"role": "system",
                     "content": "<conversation_summary>\n%s\n</conversation_summary>" % summary,
                     MEM_TAG: True})

    budget = (max_context_tokens
              - sum(est_tokens(m.get("content", "")) for m in msgs)
              - est_tokens(user_text) - 512)

    hits = []
    if recall_query:
        try:
            hits = recall(conn, session_id, recall_query, top_k=RECALL_TOP_K)
        except Exception as e:
            logger.warning("[memory] recall in build_messages failed: %s", e)
        for h in hits:
            sn = (h.get("snippet") or "")[:400]
            if sn and budget - est_tokens(sn) > 0:
                msgs.append({"role": "system",
                             "content": "<recall round=%s>\n%s\n</recall>"
                                        % (h.get("round_no"), sn),
                             MEM_TAG: True})
                budget -= est_tokens(sn)

    recent = tail_by_rounds(recent_messages, keep_recent_rounds)
    cost = sum(est_tokens(m.get("content", "")) for m in recent)
    while recent and cost > budget:
        trimmed = tail_by_rounds(recent, max(1, len(_rounds_of(recent)) - 1))
        if len(trimmed) >= len(recent):
            break
        recent = trimmed
        cost = sum(est_tokens(m.get("content", "")) for m in recent)

    msgs.extend(recent)
    if user_text:
        msgs.append({"role": "user", "content": user_text})

    try:
        total = sum(est_tokens(m.get("content", "")) for m in msgs)
        conn.execute(
            "UPDATE creative_sessions SET ctx_tokens_est=? WHERE session_id=?",
            (total, session_id))
        conn.commit()
    except Exception as e:
        logger.warning("[memory] save ctx_tokens_est failed: %s", e)
    return msgs


# ----------------------------------------------------------------------
# 压缩编排
# ----------------------------------------------------------------------
def maybe_compact(conn, session_id, messages, round_no, model=None,
                  max_context_tokens=DEFAULT_MAX_CTX,
                  keep_recent_rounds=KEEP_RECENT_ROUNDS,
                  warn_ratio=COMPACT_WARN_RATIO):
    """接近/超过预算 → 旧轮次摘要化（幂等：summary_until_round 为位点）。

    **提前压缩**（用户诉求「即将超过上下文时自动压缩」）：触发线不是"已超过"
    `max_context_tokens`，而是达到它的 `warn_ratio`（默认 85%）——留出余量，
    避免本轮就在超限边缘、下一轮必然爆掉。

    返回 (messages, info)。压缩失败降级为窗口截断（REDUN-01），绝不抛给调用方。
    """
    info = {"compacted": False, "dropped": 0, "summary_len": 0, "reason": ""}
    try:
        total = sum(est_tokens(m.get("content", "")) for m in (messages or []))
        budget = max(0, int(max_context_tokens or 0))
        trigger = int(budget * max(0.0, min(1.0, float(warn_ratio or 0))))
        info["trigger"] = trigger
        if total <= trigger:
            return messages, info

        keep = tail_by_rounds(messages, keep_recent_rounds)
        old = list(messages)[:max(0, len(messages) - len(keep))]
        if not old:
            return messages, info

        prev, until = get_summary(conn, session_id)
        if until == int(round_no or 0) and prev:
            info["reason"] = "本轮已压缩过，跳过（幂等）"
            return keep, info

        old_text = "\n".join(
            "%s：%s" % (m.get("role"), (m.get("content") or "")[:3000]) for m in old)
        new_summary = update_summary(conn, session_id, old_text, prev, model=model)
        _set_summary(conn, session_id, new_summary, until_round=int(round_no or 0))
        _log_compact_event(conn, session_id, int(round_no or 0), len(old), len(new_summary))
        info.update(compacted=True, dropped=len(old), summary_len=len(new_summary))
        return keep, info
    except Exception as e:
        logger.warning("[memory] compact failed, fallback trim: %s", e)
        info["reason"] = "压缩失败，已降级为窗口截断：" + str(e)[:120]
        return tail_by_rounds(messages, keep_recent_rounds), info


def _log_compact_event(conn, session_id, round_no, dropped, summary_len):
    """压缩事件落思考流 + 画布节点（可观测，手册 P1-3）。失败不阻断。"""
    try:
        from creative import sessions as S
        from creative import stream as ST
        summary_txt = "已压缩 %d 条历史消息 → 摘要 %d 字" % (dropped, summary_len)
        node = S.add_node(conn, session_id, "上下文压缩",
                          title="🗜 上下文压缩", status="完成",
                          content={"dropped": dropped, "round_no": round_no},
                          round_no=round_no)
        ST.publish_node_update(session_id, node)
        rec = S.add_record(
            conn, session_id, S.REC_DECISION,
            summary="🗜 " + summary_txt,
            full_text=summary_txt, node_id=node["node_id"],
            round_no=round_no)
        ST.publish_record_append(session_id, rec)
    except Exception as e:
        logger.warning("[memory] log compact event failed: %s", e)


def _current_round(conn, session_id):
    """会话当前轮次（0/空按第 1 轮）。

    【2026-09-15 规范化】记忆/笔记沉淀、上下文压缩等**会话级事件**此前写死 round_no=0，
    导致第 3 轮产生的沉淀事件在前端被归到第 1 轮（前端把 0/空统一当第 1 轮，见
    Workbench.vue roundOf）。改为读取会话当前 round_no：事件归属其产出时的轮次，
    记录/节点轮次不再出现 0，多轮追问的轮次序列保持连续 1/2/3…。
    """
    try:
        from creative import sessions as S
        rn = int((S.get_session_row(conn, session_id) or {}).get("round_no") or 0)
    except Exception:
        rn = 0
    return rn or 1


def _log_memory_update_event(conn, session_id, facts):
    """自动提炼写入核心记忆后，落「记忆更新」思考流节点（可观测，手册 §6.2）。失败不阻断。"""
    try:
        from creative import sessions as S
        from creative import stream as ST
        rn = _current_round(conn, session_id)
        items = ["%s：%s" % (f.get("title", "设定"), f.get("content", "")) for f in facts]
        node = S.add_node(conn, session_id, "记忆更新",
                          title="💡 记忆更新", status="完成",
                          content={"facts": items, "count": len(items)},
                          round_no=rn)
        ST.publish_node_update(session_id, node)
        rec = S.add_record(
            conn, session_id, S.REC_DECISION,
            summary="💡 自动提炼写入 %d 条核心记忆" % len(items),
            full_text="\n".join(items), node_id=node["node_id"],
            round_no=rn)
        ST.publish_record_append(session_id, rec)
    except Exception as e:
        logger.warning("[memory] log memory update event failed: %s", e)


# ----------------------------------------------------------------------
# 上下文仪表（前端记忆面板用）
# ----------------------------------------------------------------------
AUTO_EXTRACT_SYSTEM = """你是创作会话的「关键设定提取器」。请从本轮创作素材中抽取
**长期有效、跨会话有用**的设定事实（用户偏好、风格禁忌、已确定的人物/场景/世界观设定、
反复出现的约束），最多 5 条。每条一行，格式：标题 | 内容。不要抽取寒暄、单次临时指令、
工具调用细节。若没有值得长期记住的内容，只回一行：无。"""


def auto_extract_core(conn, session_id, model=None, max_facts=5):
    """创作完成时（session_done）自动提取关键设定 → 写入核心记忆（source='auto'）。

    设计：自动提取只**追加**独立 auto 块（block_id 前缀 auto_<sid8>_），**绝不覆盖**
    用户手动块（source='user'），避免模型误判污染用户永久记忆（REDUN-01 降级 + 最小惊讶）。
    失败/无内容 → 静默跳过（best-effort，不阻断主流程，CLOSE-02）。
    """
    from creative.llm import chat
    try:
        rows = conn.execute(
            "SELECT type, summary, full_text FROM creative_records "
            "WHERE session_id=? ORDER BY seq LIMIT 60", (session_id,)).fetchall()
        if not rows:
            return 0
        ctx = []
        for r in rows:
            d = dict(r)
            t = d.get("type")
            if t in ("用户", "输出"):
                text = (d.get("full_text") or d.get("summary") or "")[:600]
                if text.strip():
                    ctx.append("[%s] %s" % (t, text))
        if not ctx:
            return 0
        user = "本轮创作素材：\n" + "\n".join(ctx)[:3000]
        msg = chat([{"role": "system", "content": AUTO_EXTRACT_SYSTEM},
                    {"role": "user", "content": user}],
                   temperature=0.2, max_tokens=600, model=model)
        if not msg or not (msg.get("content") or "").strip():
            return 0
        lines = [ln.strip() for ln in (msg["content"].splitlines()) if ln.strip()]
        if lines and lines[0] in ("无", "无。", "无。", "None", "none"):
            return 0
        sid8 = session_id.replace("-", "")[:8]
        n = 0
        facts = []
        for ln in lines[:max_facts]:
            if "|" not in ln:
                title, content = "设定", ln
            else:
                title, content = ln.split("|", 1)
            title = title.strip()[:40] or "设定"
            content = content.strip()[:800]
            if not content:
                continue
            bid = "auto_%s_%d" % (sid8, n + 1)
            try:
                upsert_core_block(conn, bid, title=title, content=content,
                                  scope="global", pinned=0, source="auto")
                facts.append({"title": title, "content": content})
                n += 1
            except Exception as e:
                logger.warning("[memory] auto extract upsert failed: %s", e)
        logger.info("[memory] auto extract session=%s facts=%d", session_id, n)
        if facts:
            try:
                _log_memory_update_event(conn, session_id, facts)
            except Exception as e:
                logger.warning("[memory] auto extract log memory update failed: %s", e)
        return n
    except Exception as e:
        logger.warning("[memory] auto extract skipped (best-effort): %s", e)
        return 0


AUTO_EXTRACT_NOTES_SYSTEM = """你是创作会话的「会话笔记提取器」。请从本轮创作素材中，提炼
**本会话内有用、值得回看**的要点（区别于核心记忆里的长期设定）：
· 用户在本会话提出的明确偏好 / 修改反馈 / 否决项；
· 已确定的关键决策（如角色设定、风格方向、构图取舍）；
· 待办 / 未决问题 / 遗留疑问；
· 对后续轮次有参考价值的临时约定。
最多 5 条，每条一行，格式：标题 | 内容。不要抽取寒暄、工具调用细节，也不要抽取
已被写进核心记忆的长期跨会话设定。若没有值得记录的，只回一行：无。"""


def auto_extract_notes(conn, session_id, model=None, max_notes=5):
    """创作终态（session_done 完成/中断/异常）自动提取本会话要点 → 写入「笔记」(source='auto')。

    设计：与 auto_extract_core 平行的另一条沉淀路径。笔记是**会话级**（区别于核心记忆的
    跨会话永久），只记本会话可回看的内容。
    · 自动笔记天然幂等：每次重新提取前，先清空本会话旧的 source='auto' 笔记再写新的，
      避免多次终态（中断后又重开）导致自动笔记无限堆积；用户手动笔记(source='manual')不受影响。
    · 仅当本次真的抽到 ≥1 条时才替换旧 auto 笔记——抽到"无"则保留上次结果，避免把好的
      自动笔记清掉。
    · 失败/无内容 → 静默跳过（best-effort，不阻断主流程，CLOSE-02）。
    """
    from creative.llm import chat
    try:
        ensure_memory_tables(conn)  # 兼容老库补 source 列
        rows = conn.execute(
            "SELECT type, summary, full_text FROM creative_records "
            "WHERE session_id=? ORDER BY seq LIMIT 60", (session_id,)).fetchall()
        if not rows:
            return 0
        ctx = []
        for r in rows:
            d = dict(r)
            t = d.get("type")
            if t in ("用户", "输出"):
                text = (d.get("full_text") or d.get("summary") or "")[:600]
                if text.strip():
                    ctx.append("[%s] %s" % (t, text))
        if not ctx:
            return 0
        user = "本轮创作素材：\n" + "\n".join(ctx)[:3000]
        msg = chat([{"role": "system", "content": AUTO_EXTRACT_NOTES_SYSTEM},
                    {"role": "user", "content": user}],
                   temperature=0.2, max_tokens=600, model=model)
        if not msg or not (msg.get("content") or "").strip():
            return 0
        lines = [ln.strip() for ln in (msg["content"].splitlines()) if ln.strip()]
        if lines and lines[0] in ("无", "无。", "None", "none"):
            return 0
        notes = []
        for ln in lines[:max_notes]:
            if "|" not in ln:
                title, content = "要点", ln
            else:
                title, content = ln.split("|", 1)
            title = title.strip()[:40] or "要点"
            content = content.strip()[:800]
            if not content:
                continue
            notes.append({"title": title, "content": content})
        if not notes:
            return 0
        # 幂等：清空本会话旧的自动笔记后写新的（不影响手动笔记）
        conn.execute(
            "DELETE FROM creative_session_notes WHERE session_id=? AND source='auto'",
            (session_id,))
        rn = _current_round(conn, session_id)
        for n in notes:
            try:
                add_note(conn, session_id, n["content"], round_no=rn,
                         record_id="", pinned=0, source="auto")
            except Exception as e:
                logger.warning("[memory] auto extract note add failed: %s", e)
        logger.info("[memory] auto extract notes session=%s notes=%d",
                    session_id, len(notes))
        try:
            _log_note_event(conn, session_id, notes)
        except Exception as e:
            logger.warning("[memory] auto extract log note event failed: %s", e)
        return len(notes)
    except Exception as e:
        logger.warning("[memory] auto extract notes skipped (best-effort): %s", e)
        return 0


def _log_note_event(conn, session_id, notes):
    """自动提炼写入笔记后，落「笔记沉淀」思考流节点（可观测）。失败不阻断。"""
    try:
        from creative import sessions as S
        from creative import stream as ST
        rn = _current_round(conn, session_id)
        items = ["%s：%s" % (n.get("title", "要点"), n.get("content", "")) for n in notes]
        node = S.add_node(conn, session_id, "笔记沉淀",
                          title="📝 笔记沉淀", status="完成",
                          content={"facts": items, "count": len(items)},
                          round_no=rn)
        ST.publish_node_update(session_id, node)
        rec = S.add_record(
            conn, session_id, S.REC_DECISION,
            summary="📝 自动提炼写入 %d 条会话笔记" % len(items),
            full_text="\n".join(items), node_id=node["node_id"],
            round_no=rn)
        ST.publish_record_append(session_id, rec)
    except Exception as e:
        logger.warning("[memory] log note event failed: %s", e)


def context_stats(conn, session_id, messages=None, max_context_tokens=None):
    """返回上下文用量统计（条数/估算 token/压缩次数/摘要长度）。

    额外返回预算相关字段，供前端画「上下文使用指示器」：
        max_context_tokens / remaining / used_pct
    """
    summary, until = get_summary(conn, session_id)
    stats = {"session_id": session_id, "messages": 0, "tokens_est": 0,
             "compress_count": 0, "summary_len": len(summary or ""),
             "summary_until_round": until, "core_blocks": 0, "notes": 0,
             "max_context_tokens": int(max_context_tokens or DEFAULT_MAX_CTX),
             "remaining": 0, "used_pct": 0.0}
    try:
        row = conn.execute(
            "SELECT ctx_tokens_est, compress_count FROM creative_sessions "
            "WHERE session_id=?", (session_id,)).fetchone()
        if row:
            d = dict(row)
            stats["tokens_est"] = int(d.get("ctx_tokens_est") or 0)
            stats["compress_count"] = int(d.get("compress_count") or 0)
    except Exception as e:
        logger.warning("[memory] context_stats session failed: %s", e)
    if messages:
        stats["messages"] = len(messages)
        stats["tokens_est"] = sum(est_tokens(m.get("content", "")) for m in messages)
    try:
        stats["core_blocks"] = conn.execute(
            "SELECT COUNT(*) c FROM creative_core_memory").fetchone()["c"]
        stats["notes"] = conn.execute(
            "SELECT COUNT(*) c FROM creative_session_notes WHERE session_id=?",
            (session_id,)).fetchone()["c"]
    except Exception as e:
        logger.warning("[memory] context_stats counts failed: %s", e)
    # 预算派生字段（放在 tokens_est 最终确定之后计算）
    try:
        budget = int(stats.get("max_context_tokens") or DEFAULT_MAX_CTX)
        used = int(stats.get("tokens_est") or 0)
        stats["max_context_tokens"] = budget
        stats["remaining"] = max(0, budget - used)
        # 封顶 100：超预算时前端进度条不能画出界，同时保留真实 overflow 供排障
        stats["used_pct"] = (min(100.0, round(used * 100.0 / budget, 1))
                             if budget > 0 else 0.0)
        stats["overflow"] = max(0, used - budget)
    except Exception as e:
        logger.warning("[memory] context_stats budget failed: %s", e)
    return stats
