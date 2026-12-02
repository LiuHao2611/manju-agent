# -*- coding: utf-8 -*-
"""创意工坊 · 技能运行时（对齐自由画布 updream 官方 Agent Skill 协议，2026-09-28）。

来源：``docs/skill_comparison_workbench_vs_official_script_planning.md`` 全量对比结论。
官方真值源（只读，本模块不引用官方包任何代码）：
  - ``official_canvas/docs/official_skill_protocol.md``（launch-spec / fork-turn / output_artifacts）
  - ``official_canvas/docs/official_script_chat_protocol.md``（quick_actions / trace_context）

本模块只做**增量 / 旁路**，对既有业务零破坏（无创性原则）：
  1. ``/skill`` 斜杠显式触发 + fork_marker 一次性语义（官方 fork-turn + fork_marker）
  2. 技能产物 ``output_artifacts``（官方 4 产物落画布节点 → 本端落 ``creative_skill_outputs``）
  3. 项目级技能禁用 + ``skill_budget``（官方 ``/agent/skills/projects/{pid}/disabled``）
  4. 技能可观测性：``used_skills`` → ``技能`` 记录（官方 thinking 步可回溯 skill 执行）
  5. ``quick_actions`` 追问引导（官方 SSE 末事件）
  6. ``trace_id`` 落库（LOG-01）

红线：本模块**永不主动调用模型**。所有能力在用户动作（点击 / 发送）驱动下生效。
"""
import json
import logging
import re
import time
import uuid

logger = logging.getLogger("creative.skill_runtime")

# ----------------------------------------------------------------------
# 记录类型（新增，向后兼容：老记录无此类型，前端按未知类型走正文渲染兜底）
# ----------------------------------------------------------------------
REC_SKILL = "技能"          # 本轮真正生效的技能（来自 used_skills）
REC_FORK_MARKER = "fork_marker"   # 对齐官方 fork-turn 回写的 fork_marker 消息

#: 内置技能「产物契约」——对应官方 output_artifacts 的每个 artifact。
#: 模型按契约在输出 JSON 里填对应键，_parse_output 抽取后落 creative_skill_outputs。
#: 只增不减：未声明 output_schema 的技能不影响现有任何行为。
DEFAULT_ARTIFACTS = {
    "builtin-split": [{"key": "split_scenes", "name": "场景拆分表"}],
    "builtin-twist": [{"key": "twist_plan", "name": "反转点设计"}],
    "builtin-pacing": [{"key": "pacing_curve", "name": "节奏评估"}],
    "builtin-missing": [{"key": "terminology_check", "name": "术语合规自查"}],
    "builtin-dict": [{"key": "term_consistency", "name": "术语一致性"}],
}

#: 会话级「一次性技能」列名（官方 fork 语义：下一条消息重载，说完即失效）
COL_ONE_SHOT = "one_shot_skill"

#: 默认项目键（工作台无多项目概念时统一落 "default"，保证禁用/预算开箱可用）
DEFAULT_PROJECT_KEY = "default"


# ----------------------------------------------------------------------
# 建表 / 加列（幂等，对既有库无伤）
# ----------------------------------------------------------------------
def _add_col(conn, table, col, ctype):
    cols = [r["name"] if isinstance(r, dict) else r[1]
            for r in conn.execute("PRAGMA table_info(%s)" % table).fetchall()]
    if col not in cols:
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ctype))


def ensure_runtime_tables(conn):
    """幂等补齐技能运行时所需的列 / 表。已在库里的一律跳过，绝不覆盖既有数据。"""
    # ① 会话「一次性技能」（官方 fork 语义）
    _add_col(conn, "creative_sessions", COL_ONE_SHOT, "TEXT")
    # ② 技能产物契约（官方 output_artifacts）
    _add_col(conn, "creative_skills", "output_schema_json", "TEXT")
    # ③ 记录 trace_id（LOG-01）
    _add_col(conn, "creative_records", "trace_id", "TEXT")
    # ④ 技能产物落库表（官方 output_artifacts → 画布 text 节点）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_skill_outputs (
             output_id   TEXT PRIMARY KEY,
             session_id  TEXT NOT NULL,
             skill_id    TEXT,
             artifact_key TEXT,
             artifact_name TEXT,
             content     TEXT,
             round_no    INTEGER DEFAULT 0,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_skout_session ON creative_skill_outputs(session_id)")
    # ⑤ 项目级技能禁用（官方 /agent/skills/projects/{pid}/disabled）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_skill_disabled (
             id          INTEGER PRIMARY KEY AUTOINCREMENT,
             project_key TEXT NOT NULL DEFAULT 'default',
             skill_id    TEXT NOT NULL,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
             UNIQUE(project_key, skill_id)
           )"""
    )
    # ⑥ 技能预算用量（官方 skill_budget）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_skill_budget (
             id          INTEGER PRIMARY KEY AUTOINCREMENT,
             project_key TEXT NOT NULL DEFAULT 'default',
             skill_id    TEXT NOT NULL DEFAULT '',
             day         TEXT NOT NULL,
             used        INTEGER DEFAULT 0,
             UNIQUE(project_key, skill_id, day)
           )"""
    )
    conn.commit()


# ----------------------------------------------------------------------
# 小工具
# ----------------------------------------------------------------------
def _uid(prefix):
    return "%s_%s" % (prefix, uuid.uuid4().hex[:16])


def _now():
    return int(time.time())


def parse_slash_skill(text):
    """解析 ``/skill_id 剩余内容``。

    官方形态：用户直接发 ``/script-planning-optimizer-i2`` 触发技能。
    返回 ``(skill_id, rest_text)``；非斜杠指令或技能 id 非法时返回 ``(None, text)``
    （原样返回，绝不吞掉用户输入——宁可不触发也不能改用户的消息）。

    skill_id 白名单校验：只允许 ``[A-Za-z0-9._-]``，长度 ≤ 64，且实体必须存在，
    否则视为普通文本（防 `/../../etc/passwd` 之类路径穿越与任意 id 注入）。
    """
    if not isinstance(text, str) or not text.startswith("/"):
        return None, text
    stripped = text.lstrip("/")
    head = stripped.split("\n", 1)[0]
    # 取首个空白之前的一段作为 skill_id（支持 `/builtin-split 拆一下场景`）
    m = re.match(r"^([A-Za-z0-9._-]{1,64})", head)
    if not m:
        return None, text
    sid = m.group(1)
    rest = text[len("/" + sid):].strip()
    # 校验实体存在（惰性 import，避免循环依赖）
    try:
        from creative import skills as CS
        from db import get_conn
        conn = get_conn()
        try:
            if not CS.get_skill(conn, sid):
                return None, text
        finally:
            conn.close()
    except Exception as e:  # CLOSE-02：不静默吞
        logger.warning("[skill_runtime] slash skill lookup failed: %s", e)
        return None, text
    return sid, rest


def set_one_shot(conn, session_id, skill_id):
    """设置本会话「一次性技能」（官方 fork-to-agent-node 的一次性语义）。"""
    conn.execute(
        "UPDATE creative_sessions SET %s=? WHERE session_id=?" % COL_ONE_SHOT,
        (skill_id, session_id))
    conn.commit()


def get_one_shot(conn, session_id):
    row = conn.execute(
        "SELECT %s AS v FROM creative_sessions WHERE session_id=?" % COL_ONE_SHOT,
        (session_id,)).fetchone()
    if not row:
        return None
    v = row["v"] if isinstance(row, dict) else row[0]
    return v or None


def clear_one_shot(conn, session_id):
    """消费（清除）一次性技能——无论本轮成功/失败/中断都调用，保证「只生效一轮」。"""
    try:
        conn.execute(
            "UPDATE creative_sessions SET %s=NULL WHERE session_id=?" % COL_ONE_SHOT,
            (session_id,))
        conn.commit()
    except Exception as e:  # pragma: no cover
        logger.warning("[skill_runtime] clear_one_shot failed: %s", e)


def add_fork_marker(conn, sessions, session_id, skill_id, node_id=None, round_no=0):
    """落一条官方同构 fork_marker 记录（对齐官方 fork-turn 的 marker_content）。

    官方文案（2026-09-24 抓包）：「用户上一轮对话激活了 X 这个 skill，画布里的节点 id 为 N。
    该 skill 已经 fork 到画布 Agent 节点执行…只有用户再次以 /skill 显式开头时，才允许加载 skill。」
    """
    from creative import skills as CS
    from db import get_conn
    name = skill_id
    try:
        conn0 = get_conn()
        try:
            sk = CS.get_skill(conn0, skill_id)
            name = (sk or {}).get("name") or skill_id
        finally:
            conn0.close()
    except Exception:
        pass
    body = ("用户以 `/%s` 显式触发，已激活技能「%s」（一次性）：本轮及下一条消息加载该技能，"
            "之后不再自动生效。只有再次以 `/skill_id` 开头时，才允许重新加载 skill。"
            % (skill_id, name))
    # 摘要同时带技能名与 skill_id：前端卡片可读，排查时能按 id 定位（不靠中文名猜）。
    return sessions.add_record(conn, session_id, REC_FORK_MARKER,
                               summary="⚡ fork 技能「%s」(%s)" % (name, skill_id),
                               full_text=body,
                               node_id=node_id, round_no=round_no)


# ----------------------------------------------------------------------
# 项目级技能禁用 + skill_budget
# ----------------------------------------------------------------------
def list_disabled(conn, project_key=None):
    key = project_key or DEFAULT_PROJECT_KEY
    rows = conn.execute(
        "SELECT skill_id FROM creative_skill_disabled WHERE project_key=?",
        (key,)).fetchall()
    return [ (r["skill_id"] if isinstance(r, dict) else r[0]) for r in rows ]


def set_disabled(conn, skill_id, disabled, project_key=None):
    """开启/关闭某技能的项目级禁用。返回当前禁用列表。"""
    key = project_key or DEFAULT_PROJECT_KEY
    if disabled:
        conn.execute(
            "INSERT OR IGNORE INTO creative_skill_disabled (project_key, skill_id) VALUES (?,?)",
            (key, skill_id))
    else:
        conn.execute(
            "DELETE FROM creative_skill_disabled WHERE project_key=? AND skill_id=?",
            (key, skill_id))
    conn.commit()
    return list_disabled(conn, key)


def budget_state(conn, project_key=None):
    """技能预算（对齐官方 skill_budget）。未配置额度时如实返回未限制，不伪造数字。"""
    key = project_key or DEFAULT_PROJECT_KEY
    day = time.strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT skill_id, used FROM creative_skill_budget WHERE project_key=? AND day=?",
        (key, day)).fetchall()
    per_skill = {}
    for r in rows:
        sid = r["skill_id"] if isinstance(r, dict) else r[0]
        used = r["used"] if isinstance(r, dict) else r[1]
        per_skill[sid or "__total__"] = int(used or 0)
    total = sum(v for k, v in per_skill.items() if k != "__total__")
    return {
        "project_key": key,
        "day": day,
        "limit": None,           # 未配置 => 不限制（如实，不编造额度）
        "used_total": total,
        "remaining": None,       # limit 为 None 时剩余也无意义
        "by_skill": per_skill,
    }


def bump_budget(conn, skill_id, project_key=None, n=1):
    """记录一次技能激活（幂等键 project_key+skill_id+day）。"""
    key = project_key or DEFAULT_PROJECT_KEY
    day = time.strftime("%Y-%m-%d")
    conn.execute(
        """INSERT INTO creative_skill_budget (project_key, skill_id, day, used)
           VALUES (?,?,?,?) ON CONFLICT(project_key, skill_id, day)
           DO UPDATE SET used = used + excluded.used""",
        (key, skill_id, day, int(n)))
    conn.commit()


# ----------------------------------------------------------------------
# 技能产物（官方 output_artifacts）
# ----------------------------------------------------------------------
def artifacts_of(conn, skill_id):
    """取技能的产物契约。查不到 schema 时用内置默认值；仍查不到返回 []。"""
    try:
        from creative import skills as CS
        sk = CS.get_skill(conn, skill_id)
    except Exception:
        sk = None
    raw = (sk or {}).get("output_schema_json") or ""
    items = []
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                items = [x for x in data if isinstance(x, dict) and x.get("key")]
            elif isinstance(data, dict):
                items = [{"key": k, "name": v} for k, v in data.items()]
        except Exception as e:
            logger.warning("[skill_runtime] bad output_schema_json for %s: %s", skill_id, e)
    if not items:
        items = DEFAULT_ARTIFACTS.get(skill_id, [])
    return items


def extract_artifacts(conn, session_id, skill_ids, parsed, round_no=0):
    """从模型输出 JSON 里按产物契约抽取技能产物并落库。

    返回 ``{skill_id: [{key, name, content}]}``（仅含抽取到的）。契约外的键一律不取，
    保证既有输出字段完全不受影响（无创）。
    """
    out = {}
    if not skill_ids or not isinstance(parsed, dict):
        return out
    try:
        for sid in skill_ids:
            items = artifacts_of(conn, sid)
            got = []
            for it in items:
                val = parsed.get(it.get("key"))
                if val in (None, ""):
                    continue
                text = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                got.append({"key": it["key"], "name": it.get("name") or it["key"],
                            "content": text[:20000]})
            if not got:
                continue
            out[sid] = got
            for g in got:
                conn.execute(
                    """INSERT INTO creative_skill_outputs
                       (output_id, session_id, skill_id, artifact_key, artifact_name,
                        content, round_no, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (_uid("sko"), session_id, sid, g["key"], g["name"],
                     g["content"], int(round_no or 0), _now()))
    except Exception as e:  # CLOSE-02：不静默吞，落日志且不影响成品落盘
        logger.warning("[skill_runtime] extract_artifacts failed: %s", e)
        return out
    conn.commit()
    return out


def list_artifacts(conn, session_id):
    rows = conn.execute(
        "SELECT * FROM creative_skill_outputs WHERE session_id=? ORDER BY round_no, rowid",
        (session_id,)).fetchall()
    return [dict(r) for r in rows]


# ----------------------------------------------------------------------
# quick_actions（官方 SSE 末事件）
# ----------------------------------------------------------------------
def extract_quick_actions(parsed, limit=4):
    """从输出 JSON 抽 quick_actions，规整成官方同构结构。

    官方真值：``[{"label": "继续写场4B教导处交锋", "action_type": "send_message",
    "payload": {"text": "…"}, "style": "default"}]``
    """
    raw = (parsed or {}).get("quick_actions")
    if not isinstance(raw, list):
        return []
    out = []
    for it in raw[:limit]:
        if not isinstance(it, dict):
            continue
        label = str(it.get("label") or "").strip()
        if not label:
            continue
        payload = it.get("payload") or {}
        text = payload.get("text") if isinstance(payload, dict) else str(payload)
        if not text:
            text = label          # 无 payload 时退回 label，保证按钮可点（不假动作）
        out.append({
            "label": label[:60],
            "action_type": str(it.get("action_type") or "send_message"),
            "payload": {"text": str(text)[:500]},
            "style": str(it.get("style") or "default"),
        })
    return out
