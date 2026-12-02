# -*- coding: utf-8 -*-
"""创意工坊·会话管理（M3-2 会话 CRUD / 持久化）。

依据《灵感创作模块·开发手册》§3 表结构 + §4 功能 M3-2。

表（手册 §3，补充字段以承载"时间戳 + 耗时 + 模型名"与列表展示）：
    creative_sessions  会话（一次主题创作 = 一个会话，决策④）
    creative_nodes     画布节点（细粒度：每次工具调用/关键动作一个节点，决策①）
    creative_records   思考流记录（摘要 + 全文两级，决策②）
    creative_outputs   成品（主图 + 变体 A/B/C + 会话内出图历史）

状态机（CLOSE-01）：草稿 → 进行中 → (已完成 | 中断 | 归档)，终态收敛不回退。
"""
import json
import time
import uuid
import logging
import os

logger = logging.getLogger("creative.sessions")

#: 项目根（server/creative/sessions.py → 上溯 3 层 = D:\AI\manju_agent）；文件实体落盘在
#: PROJECT_ROOT/outputs/workbench/{session_id}/{output_id}.json（FS-03：仅限 D:\AI）。
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
#: 成品文件实体根目录（生成结果存为文件，对标自由画布 file_entity 落库）
WORKBENCH_OUT_DIR = os.path.join(_PROJECT_ROOT, "outputs", "workbench")


#: 会话状态（CLOSE-01：终态收敛）
STATUS_DRAFT = "草稿"
STATUS_RUNNING = "进行中"
STATUS_ABORTED = "中断"
STATUS_DONE = "已完成"
STATUS_ARCHIVED = "归档"

ALL_STATUS = (STATUS_DRAFT, STATUS_RUNNING, STATUS_ABORTED,
              STATUS_DONE, STATUS_ARCHIVED)

#: 思考流记录类型（手册 §4 M2-1）
REC_USER = "用户"
REC_THINK = "思考"
REC_TOOL = "工具"
REC_HIT = "命中"
REC_MISS = "缺失"
REC_DECISION = "决策"
REC_OUTPUT = "输出"
#: 【技能运行时·2026-09-28】对齐自由画布 updream 官方 Agent Skill 协议新增的两类记录。
#: REC_SKILL      = 本轮真正生效的技能（模型按 used_skills 契约声明）
#: REC_FORK_MARKER= 官方 fork-turn 回写的 fork_marker 消息（/skill 斜杠触发时出现）
#: 新增类型不影响既有 5 类记录：前端不认识的类型走正文渲染兜底，历史数据零变化。
REC_SKILL = "技能"
REC_FORK_MARKER = "fork_marker"


def ensure_session_tables(conn):
    """建会话四表（幂等，对既有库无创）。"""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_sessions (
             session_id   TEXT PRIMARY KEY,
             title        TEXT,
             status       TEXT NOT NULL DEFAULT '草稿',
             mode         TEXT,
             input        TEXT,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_csess_status ON creative_sessions(status)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_csess_updated ON creative_sessions(updated_at)")
    # 【多轮迭代润色】agent 工作记忆 + 轮次（幂等，既有库无伤）
    _add_col_if_missing(conn, "creative_sessions", "ctx_json", "TEXT")
    _add_col_if_missing(conn, "creative_sessions", "round_no", "INTEGER DEFAULT 0")
    # 【角色系统打通】会话级角色（M1 规划 §6.2：切换角色 = 会话维度，历史可追溯）
    _add_col_if_missing(conn, "creative_sessions", "role_id", "TEXT")
    # 【Phase 4：技能加载】本会话「激活」的技能（叠加层，独立于角色静态 skills_json）
    _add_col_if_missing(conn, "creative_sessions", "activated_skills", "TEXT")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_nodes (
             node_id          TEXT PRIMARY KEY,
             session_id       TEXT NOT NULL,
             seq              INTEGER NOT NULL,
             node_type        TEXT NOT NULL,
             title            TEXT,
             status           TEXT NOT NULL DEFAULT '进行中',
             content_snapshot TEXT,
             created_at       TIMESTAMP DEFAULT (strftime('%s','now')),
             updated_at       TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cnode_session ON creative_nodes(session_id, seq)")
    _add_col_if_missing(conn, "creative_nodes", "round_no", "INTEGER DEFAULT 0")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_records (
             record_id    TEXT PRIMARY KEY,
             session_id   TEXT NOT NULL,
             node_id      TEXT,
             seq          INTEGER NOT NULL DEFAULT 0,
             type         TEXT NOT NULL,
             summary      TEXT,
             full_text    TEXT,
             tool_data    TEXT,
             model        TEXT,
             duration_ms  INTEGER,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_crec_session ON creative_records(session_id, seq)")

    # 【指标展示】creative_records 追加上 token 四列（幂等，既有库无伤）
    for col, ctype in (("in_tokens", "INTEGER"), ("out_tokens", "INTEGER"),
                        ("cache_hit_tokens", "INTEGER"), ("hit_rate", "REAL")):
        _add_col_if_missing(conn, "creative_records", col, ctype)
    # 【多轮迭代润色】记录归属轮次（幂等）
    _add_col_if_missing(conn, "creative_records", "round_no", "INTEGER DEFAULT 0")
    # 【模型思考过程】reasoning_content 字段，向后兼容老库
    _add_col_if_missing(conn, "creative_records", "reasoning", "TEXT")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_outputs (
             output_id    TEXT PRIMARY KEY,
             session_id   TEXT NOT NULL,
             variant      TEXT NOT NULL DEFAULT '主图',
             image_url    TEXT,
             params       TEXT,
             seq          INTEGER NOT NULL DEFAULT 0,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS inspiration_collection (
             item_id     TEXT PRIMARY KEY,
             user_id     TEXT,
             item_type   TEXT NOT NULL,
             session_id  TEXT,
             content     TEXT,
             origin_tags TEXT,
             project_id  TEXT,
             purpose     TEXT,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS user_recipes (
             recipe_id   TEXT PRIMARY KEY,
             user_id     TEXT,
             name        TEXT NOT NULL,
             tag_ids     TEXT,
             note        TEXT,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_col_session ON inspiration_collection(session_id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rec_user ON user_recipes(user_id)")
    conn.commit()

    # 【技能运行时·2026-09-28】对齐自由画布 updream 官方 Agent Skill 协议：
    # 幂等补齐 one_shot_skill 列 / skills.output_schema_json 列 / records.trace_id 列
    # 与 creative_skill_outputs|disabled|budget 三张运行时表。
    # 惰性 import（skill_runtime 亦反向惰性引用 sessions，无模块级循环依赖）；
    # 失败只告警不阻断既有建表（CLOSE-02：落日志，绝不静默）。
    try:
        from creative import skill_runtime as _SR
        _SR.ensure_runtime_tables(conn)
    except Exception as _e:
        logger.warning("[sessions] skill_runtime tables ensure failed: %s", _e)


def _uid(prefix):
    return "%s_%s" % (prefix, uuid.uuid4().hex[:16])


# ----------------------------------------------------------------------
# 会话 CRUD
# ----------------------------------------------------------------------
def create_session(conn, title=None, mode=None, input_data=None):
    """新建会话（草稿态）。返回 session dict。"""
    ensure_session_tables(conn)
    sid = _uid("cs")
    now = int(time.time())
    conn.execute(
        """INSERT INTO creative_sessions
           (session_id, title, status, mode, input, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?)""",
        (sid, (title or "未命名创作")[:200], STATUS_DRAFT,
         (mode or "")[:40],
         json.dumps(input_data or {}, ensure_ascii=False)[:4000],
         now, now))
    conn.commit()
    return get_session(conn, sid)


def get_session_row(conn, session_id):
    """取会话原始行（不含子节点/记录/成品，轻量）。不存在返回 None。"""
    row = conn.execute(
        "SELECT * FROM creative_sessions WHERE session_id=?", (session_id,)).fetchone()
    return dict(row) if row else None


def get_session(conn, session_id):
    """取单个会话（含 nodes/records/outputs）。不存在返回 None。

    注意：agent 工作记忆 `ctx_json` 可能很大且只用于后端追问续写，
    不下发给前端（避免详情接口膨胀）。
    """
    s = get_session_row(conn, session_id)
    if not s:
        return None
    s.pop("ctx_json", None)
    s["input"] = _safe_json(s.get("input"))
    s["nodes"] = list_nodes(conn, session_id)
    s["records"] = list_records(conn, session_id)
    s["outputs"] = list_outputs(conn, session_id)
    return s


def list_sessions(conn, status=None, limit=50, offset=0):
    """会话列表（按更新时间倒序）。status=None 表示全部；归档默认排在最后。"""
    ensure_session_tables(conn)
    sql = "SELECT * FROM creative_sessions"
    params = []
    if status:
        sql += " WHERE status=?"
        params.append(status)
    sql += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
    params += [int(limit), int(offset)]
    rows = conn.execute(sql, tuple(params)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["input"] = _safe_json(d.get("input"))
        out.append(d)
    return out


def update_session(conn, session_id, title=None, status=None, mode=None,
                   ctx_json=None, round_no=None, role_id=None, activated_skills=None):
    """更新会话标题/状态/模式（只更新传入的字段）。返回更新后的 dict。

    ctx_json / round_no 供 agent 多轮追问持久化上下文用（见 save_agent_ctx）。
    role_id：会话绑定的角色（M1 多角色库；创作链路按它拼 system prompt）。
    activated_skills：本会话「激活」的技能 id 列表（Phase 4；JSON 文本）。
    """
    sets, params = [], []
    if title is not None:
        sets.append("title=?"); params.append(str(title)[:200])
    if status is not None:
        if status not in ALL_STATUS:
            raise ValueError("非法会话状态: %s" % status)
        sets.append("status=?"); params.append(status)
    if mode is not None:
        sets.append("mode=?"); params.append(str(mode)[:40])
    if role_id is not None:
        sets.append("role_id=?"); params.append(str(role_id)[:64])
    if ctx_json is not None:
        sets.append("ctx_json=?"); params.append(ctx_json)
    if round_no is not None:
        sets.append("round_no=?"); params.append(int(round_no))
    if activated_skills is not None:
        sets.append("activated_skills=?")
        params.append(json.dumps(activated_skills, ensure_ascii=False)
                     if isinstance(activated_skills, (list, dict)) else str(activated_skills))
    if not sets:
        return get_session(conn, session_id)
    sets.append("updated_at=?")
    params.append(int(time.time()))
    params.append(session_id)
    conn.execute(
        "UPDATE creative_sessions SET %s WHERE session_id=?" % ",".join(sets),
        tuple(params))
    conn.commit()
    return get_session(conn, session_id)


def delete_session(conn, session_id):
    """删除会话及其全部子节点/记录/成品（级联，硬删）。

    手册 10.1⑥：删除操作由前端弹确认后调用；本函数只负责干净地删。
    返回删除的会话数（0 表示不存在，幂等）。
    """
    for tbl in ("creative_nodes", "creative_records", "creative_outputs"):
        conn.execute("DELETE FROM %s WHERE session_id=?" % tbl, (session_id,))
    cur = conn.execute(
        "DELETE FROM creative_sessions WHERE session_id=?", (session_id,))
    conn.commit()
    return cur.rowcount


def export_session(conn, session_id):
    """导出会话全过程（含节点/记录/成品），可直接落 JSON 文件。"""
    s = get_session(conn, session_id)
    if not s:
        return None
    s["exported_at"] = int(time.time())
    return s


# ----------------------------------------------------------------------
# 节点 / 记录 / 成品
# ----------------------------------------------------------------------
def add_node(conn, session_id, node_type, title=None, status="进行中",
             content=None, round_no=0):
    """新增画布节点。seq 自动递增。返回 node dict。

    round_no：所属创作轮次（多轮追问：第 N 轮），默认 0 表示未标注（旧数据）。
    """
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM creative_nodes WHERE session_id=?",
        (session_id,)).fetchone()
    seq = int(row["m"]) + 1
    nid = _uid("cn")
    now = int(time.time())
    conn.execute(
        """INSERT INTO creative_nodes
           (node_id, session_id, seq, node_type, title, status,
            content_snapshot, round_no, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (nid, session_id, seq, (node_type or "")[:40], (title or "")[:200],
         status, json.dumps(content or {}, ensure_ascii=False),
         int(round_no or 0), now, now))
    conn.commit()
    return {"node_id": nid, "session_id": session_id, "seq": seq,
            "node_type": node_type, "title": title, "status": status,
            "content_snapshot": content or {}, "round_no": int(round_no or 0),
            "created_at": now, "updated_at": now}


def update_node(conn, node_id, status=None, content=None, title=None):
    """更新节点状态/快照（状态色：完成/进行中/警告/失败）。"""
    sets, params = [], []
    if status is not None:
        sets.append("status=?"); params.append(status)
    if content is not None:
        sets.append("content_snapshot=?")
        params.append(json.dumps(content, ensure_ascii=False))
    if title is not None:
        sets.append("title=?"); params.append(str(title)[:200])
    if not sets:
        return None
    sets.append("updated_at=?")
    params.append(int(time.time()))
    params.append(node_id)
    conn.execute(
        "UPDATE creative_nodes SET %s WHERE node_id=?" % ",".join(sets),
        tuple(params))
    conn.commit()
    row = conn.execute(
        "SELECT * FROM creative_nodes WHERE node_id=?", (node_id,)).fetchone()
    return dict(row) if row else None


def list_nodes(conn, session_id):
    rows = conn.execute(
        "SELECT * FROM creative_nodes WHERE session_id=? ORDER BY seq",
        (session_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["content_snapshot"] = _safe_json(d.get("content_snapshot"))
        out.append(d)
    return out


def add_record(conn, session_id, type_, summary, full_text="", node_id=None,
               tool_data=None, model="", duration_ms=0,
               in_tokens=0, out_tokens=0, cache_hit_tokens=0, hit_rate=None,
               round_no=0, reasoning=None, trace_id=None):
    """追加一条思考流记录。返回 record dict（含 record_id，供 WS 对账）。

    token 四列：in_tokens/out_tokens 为当次 LLM 调用的输入/输出 token；
    cache_hit_tokens 为命中 prompt 缓存的 token（OpenAI usage.prompt_tokens_details.cached_tokens）；
    hit_rate 命中率，未显式传入时由 cache_hit_tokens/in_tokens 计算（in_tokens=0 记 0，不编造）。
    round_no：所属创作轮次（多轮追问：第 N 轮）。
    trace_id：全链路追踪 ID（LOG-01）。老库无此列时惰性加列，既有数据零影响；
    加列失败（只读库等极端场景）则只告警、本次记录仍照常落库（不因埋点丢数据）。
    """
    # 【技能运行时】trace_id 落库（LOG-01）：老库无此列时惰性补列，补不出来也不丢记录。
    # 列存在性每次调用查一次 PRAGMA（轻量），避免固定列清单在老库上直接报
    # "table creative_records has no column named trace_id"。
    _has_trace_col = False
    if trace_id:
        try:
            _cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(creative_records)").fetchall()]
            if "trace_id" in _cols:
                _has_trace_col = True
            else:
                from creative import skill_runtime as _SR
                _SR.ensure_runtime_tables(conn)
                _has_trace_col = True
        except Exception as _e:
            logger.warning("[sessions] trace_id column ensure failed: %s", _e)
            trace_id = None
    in_tokens = int(in_tokens or 0)
    out_tokens = int(out_tokens or 0)
    cache_hit_tokens = int(cache_hit_tokens or 0)
    if hit_rate is None:
        hit_rate = (cache_hit_tokens / in_tokens) if in_tokens else 0
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM creative_records WHERE session_id=?",
        (session_id,)).fetchone()
    seq = int(row["m"]) + 1
    rid = _uid("cr")
    _vals = [rid, session_id, node_id, seq, (type_ or "")[:20],
             (summary or "")[:500], full_text or "", reasoning or "",
             json.dumps(tool_data or {}, ensure_ascii=False),
             (model or "")[:120], int(duration_ms or 0),
             in_tokens, out_tokens, cache_hit_tokens, float(hit_rate),
             int(round_no or 0)]
    _cols = ("record_id, session_id, node_id, seq, type, summary, full_text, "
             "reasoning, tool_data, model, duration_ms, in_tokens, out_tokens, "
             "cache_hit_tokens, hit_rate, round_no")
    if _has_trace_col:
        _cols += ", trace_id"
        _vals.append(trace_id or "")
    _vals.append(int(time.time()))
    conn.execute(
        "INSERT INTO creative_records (%s, created_at) VALUES (%s)"
        % (_cols, ",".join(["?"] * len(_vals))), tuple(_vals))
    conn.commit()
    return {"record_id": rid, "session_id": session_id, "node_id": node_id,
            "seq": seq, "type": type_, "summary": summary,
            "full_text": full_text, "reasoning": reasoning or "",
            "tool_data": tool_data or {},
            "model": model, "duration_ms": duration_ms,
            "in_tokens": in_tokens, "out_tokens": out_tokens,
            "cache_hit_tokens": cache_hit_tokens, "hit_rate": hit_rate,
            "round_no": int(round_no or 0), "trace_id": trace_id or "",
            "created_at": int(time.time())}


def update_record(conn, record_id, full_text=None, reasoning=None, summary=None,
                  model=None, duration_ms=None, in_tokens=None, out_tokens=None,
                  cache_hit_tokens=None):
    """流式传输：按 record_id 增量更新已落库记录（partial content / 指标）。

    仅更新显式传入的字段，未传入保持原值（避免覆盖）。供 stream.py 的
    record_update 事件对应「前端增量刷新」使用。
    """
    sets, vals = [], []
    if full_text is not None:
        sets.append("full_text=?")
        vals.append(full_text)
    if reasoning is not None:
        sets.append("reasoning=?")
        vals.append(reasoning)
    if summary is not None:
        sets.append("summary=?")
        vals.append((summary or "")[:500])
    if model is not None:
        sets.append("model=?")
        vals.append((model or "")[:120])
    if duration_ms is not None:
        sets.append("duration_ms=?")
        vals.append(int(duration_ms or 0))
    if in_tokens is not None:
        sets.append("in_tokens=?")
        vals.append(int(in_tokens or 0))
    if out_tokens is not None:
        sets.append("out_tokens=?")
        vals.append(int(out_tokens or 0))
    if cache_hit_tokens is not None:
        sets.append("cache_hit_tokens=?")
        vals.append(int(cache_hit_tokens or 0))
    if not sets:
        return
    conn.execute(
        "UPDATE creative_records SET %s WHERE record_id=?" % ",".join(sets),
        vals + [record_id])
    conn.commit()


# ----------------------------------------------------------------------
# 多轮迭代：agent 工作记忆（ctx_json）持久化
# ----------------------------------------------------------------------
#: 上下文裁剪阈值（防 ctx_json 无限膨胀：只留 system + 最近 N 条 + 单条截断）
CTX_MAX_MESSAGES = 40
CTX_MAX_CHARS = 6000


def get_agent_ctx(conn, session_id):
    """读回 agent 工作记忆 messages（多轮追问续写用）。无记录返回 []。"""
    row = conn.execute(
        "SELECT ctx_json FROM creative_sessions WHERE session_id=?",
        (session_id,)).fetchone()
    if not row:
        return []
    raw = row[0] if not isinstance(row, dict) else row.get("ctx_json")
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except Exception:
        logger.warning("[sessions] bad ctx_json for %s", session_id)
        return []


def save_agent_ctx(conn, session_id, messages, round_no=None):
    """持久化 agent 工作记忆 + 轮次（多轮追问续写的唯一入口）。"""
    return update_session(
        conn, session_id,
        ctx_json=json.dumps(_trim_ctx(messages or []), ensure_ascii=False),
        round_no=round_no)


def _trim_ctx(messages, max_messages=CTX_MAX_MESSAGES, max_chars=CTX_MAX_CHARS):
    """裁剪上下文：保留 system 首条 + 最近 max_messages-1 条，单条内容截断。"""
    msgs = list(messages or [])
    if not msgs:
        return []
    head, rest = [], msgs
    if msgs[0].get("role") == "system":
        head, rest = [msgs[0]], msgs[1:]
    keep = head + rest[-(max_messages - len(head)):]
    out = []
    for m in keep:
        d = dict(m)
        c = d.get("content")
        if isinstance(c, str) and len(c) > max_chars:
            d["content"] = c[:max_chars] + "…(已截断)"
        out.append(d)
    return out


def _add_col_if_missing(conn, table, col, ctype):
    """幂等加列：列已存在则跳过（避免 ALTER 重复执行报错）。"""
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table).fetchall()]
        if col not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ctype))
    except Exception:
        logger.warning("[sessions] add col failed %s.%s", table, col)


def model_usage(conn):
    """按模型聚合 token 消耗（供工作台模型下拉显示「累计 X.XM tok」）。

    数据源：creative_records（每次 LLM 调用落一行，含 model/in_tokens/out_tokens）。
    统计口径：total_tokens = Σ(in_tokens + out_tokens)，call_count = 记录条数。
    model 为空的记录（工具/用户记录）不计入。
    """
    try:
        rows = conn.execute(
            """SELECT model,
                      SUM(COALESCE(in_tokens,0) + COALESCE(out_tokens,0)) AS total_tokens,
                      COUNT(*) AS call_count,
                      MAX(created_at) AS last_used
               FROM creative_records
               WHERE model IS NOT NULL AND TRIM(model) != ''
               GROUP BY model
               ORDER BY total_tokens DESC"""
        ).fetchall()
    except Exception:
        logger.exception("[sessions] model_usage query failed")
        return []
    return [{"model": r["model"],
             "total_tokens": int(r["total_tokens"] or 0),
             "call_count": int(r["call_count"] or 0),
             "last_used": int(r["last_used"] or 0)} for r in rows]


def list_records(conn, session_id):
    rows = conn.execute(
        "SELECT * FROM creative_records WHERE session_id=? ORDER BY seq",
        (session_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["tool_data"] = _safe_json(d.get("tool_data"))
        out.append(d)
    return out


def add_output(conn, session_id, image_url, variant="主图", params=None):
    """新增成品（同 variant 追加为出图历史，seq 递增）。返回 output dict。"""
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM creative_outputs WHERE session_id=?",
        (session_id,)).fetchone()
    seq = int(row["m"]) + 1
    oid = _uid("co")
    conn.execute(
        """INSERT INTO creative_outputs
           (output_id, session_id, variant, image_url, params, seq, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (oid, session_id, (variant or "主图")[:20], (image_url or "")[:1000],
         json.dumps(params or {}, ensure_ascii=False), seq, int(time.time())))
    conn.commit()
    return {"output_id": oid, "session_id": session_id, "variant": variant,
            "image_url": image_url, "params": params or {}, "seq": seq,
            "created_at": int(time.time())}


def list_outputs(conn, session_id):
    rows = conn.execute(
        "SELECT * FROM creative_outputs WHERE session_id=? ORDER BY seq",
        (session_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["params"] = _safe_json(d.get("params"))
        out.append(d)
    return out


def _safe_json(s):
    if not s:
        return {}
    try:
        v = json.loads(s)
        return v if isinstance(v, (dict, list)) else {}
    except Exception:
        logger.warning("[sessions] bad json field: %s", str(s)[:100])
        return {}


# ----------------------------------------------------------------------
# 成品文件实体（Phase 3：生成结果存为文件，对标自由画布 file_entity）
# ----------------------------------------------------------------------
def _atomic_write(fp, text):
    """原子写文本（.part + os.replace；异常清理半截文件，OPS-01）。"""
    tp = fp + ".part"
    try:
        with open(tp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tp, fp)
    except Exception:
        if os.path.exists(tp):
            try:
                os.remove(tp)
            except Exception:
                pass
        raise


def write_output_file(session_id, output_id, data):
    """写成品文件实体（双写），返回 **Markdown** 的相对路径（file_entity 主文件）。

    落盘目录：outputs/workbench/{session_id}/（FS-03：仅限 D:/AI）。
    - {oid}.md  ：Markdown（人可直读剧本/分镜/提示词；前端「📖 查看」侧边栏 + 下载）
    - {oid}.json：原始结构化数据（程序消费；DB 仍保留节点 content / REC_OUTPUT 双写）
    """
    from creative.output_md import render_output_md
    d = os.path.join(WORKBENCH_OUT_DIR, session_id)
    os.makedirs(d, exist_ok=True)
    _atomic_write(os.path.join(d, output_id + ".md"), render_output_md(data))
    _atomic_write(os.path.join(d, output_id + ".json"),
                  json.dumps(data, ensure_ascii=False, indent=2))
    return "workbench/%s/%s.md" % (session_id, output_id)


def read_output_file(session_id, output_id):
    """读取成品 JSON 实体；不存在返回 None（由调用方决定 404 还是降级）。"""
    fp = os.path.join(WORKBENCH_OUT_DIR, session_id, output_id + ".json")
    if not os.path.exists(fp):
        return None
    try:
        with open(fp, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("[sessions] read output file failed: %s", e)
        return None


def read_output_md(session_id, output_id):
    """读取成品 Markdown 实体；文件缺失时用 JSON 原始数据**即时渲染**（兼容旧记录）。

    都不存在 → None（由调用方决定 404）。
    """
    fp = os.path.join(WORKBENCH_OUT_DIR, session_id, output_id + ".md")
    if os.path.exists(fp):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            logger.warning("[sessions] read output md failed: %s", e)
    data = read_output_file(session_id, output_id)
    if data is None:
        return None
    try:
        from creative.output_md import render_output_md
        return render_output_md(data)
    except Exception as e:
        logger.warning("[sessions] render output md failed: %s", e)
        return None


def output_file_abs(session_id, output_id):
    return os.path.join(WORKBENCH_OUT_DIR, session_id, output_id + ".json")


def output_md_abs(session_id, output_id):
    return os.path.join(WORKBENCH_OUT_DIR, session_id, output_id + ".md")

