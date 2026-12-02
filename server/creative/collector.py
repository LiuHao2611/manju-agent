# -*- coding: utf-8 -*-
"""灵感收藏（M4-1）+ 落入项目标记。

灵感收藏：一次创作会话产出的灵感卡/成品/画面卡/剧情卡/情绪卡，落库到
inspiration_collection，跨项目可用（手册 M4-1）。
落入项目：把收藏项标记到某个短剧项目（project_id + purpose），best-effort 推送给
项目系统；未对接项目系统时只落库标记，不破坏 P0-P4 既有逻辑。
"""
import logging
import json
import time
import uuid

logger = logging.getLogger("creative.collector")

ITEM_TYPES = ("灵感卡", "成品", "画面卡", "剧情卡", "情绪卡")


def _uid(prefix):
    return "%s_%s" % (prefix, uuid.uuid4().hex[:16])


def _safe_json(v, default=None):
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return default


def collect_item(conn, session_id, item_type, content, origin_tags=None, user_id=None):
    if item_type not in ITEM_TYPES:
        raise ValueError("unknown item_type: %s" % item_type)
    item_id = _uid("ci")
    now = int(time.time())
    conn.execute(
        """INSERT INTO inspiration_collection
           (item_id, user_id, item_type, session_id, content, origin_tags, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (item_id, user_id, item_type, session_id,
         json.dumps(content, ensure_ascii=False)[:8000],
         json.dumps(origin_tags or [], ensure_ascii=False), now))
    conn.commit()
    return item_id


def list_collection(conn, user_id=None, item_type=None, limit=100, offset=0):
    sql = "SELECT * FROM inspiration_collection WHERE 1=1"
    args = []
    if user_id:
        sql += " AND user_id=?"
        args.append(user_id)
    if item_type:
        sql += " AND item_type=?"
        args.append(item_type)
    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["content"] = _safe_json(d.get("content"), {})
        d["origin_tags"] = _safe_json(d.get("origin_tags"), [])
        out.append(d)
    return out


def get_collection_item(conn, item_id):
    r = conn.execute("SELECT * FROM inspiration_collection WHERE item_id=?", (item_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["content"] = _safe_json(d.get("content"), {})
    d["origin_tags"] = _safe_json(d.get("origin_tags"), [])
    return d


def fall_into_project(conn, item_id, project_id, purpose):
    """标记收藏项落入某项目（带用途）。best-effort 调项目系统写入资源。"""
    row = get_collection_item(conn, item_id)
    if not row:
        return None
    conn.execute(
        "UPDATE inspiration_collection SET project_id=?, purpose=? WHERE item_id=?",
        (project_id, purpose, item_id))
    conn.commit()
    # best-effort：调用项目系统把 content 落到对应阶段（带词条来源）。
    # 项目系统资源写入端点需对接后启用，这里先记录意图，不擅自改项目表。
    project_result = _push_to_project(row, project_id, purpose)
    return {
        "item_id": item_id,
        "project_id": project_id,
        "purpose": purpose,
        "project_result": project_result,
    }


def _push_to_project(row, project_id, purpose):
    """占位：真实把 content 写入项目阶段（带词条来源）。

    需在项目系统 API 确认后实现（写入 assets / 分镜 / 角色卡等）。
    当前仅返回已接收标记，避免破坏 P0-P4 既有逻辑。
    """
    return {"status": "marked", "note": "已标记落入项目，阶段写入待项目系统对接"}


def delete_collection_item(conn, item_id):
    conn.execute("DELETE FROM inspiration_collection WHERE item_id=?", (item_id,))
    conn.commit()
