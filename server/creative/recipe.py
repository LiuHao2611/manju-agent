# -*- coding: utf-8 -*-
"""我的配方（M4-1 用户配方 CRUD）。

配方 = 一组关联词条 + 说明，落库 user_recipes，跨项目可复用（手册 M4-1）。
"""
import logging
import json
import time
import uuid

logger = logging.getLogger("creative.recipe")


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


def save_recipe(conn, name, tag_ids=None, note="", user_id=None):
    if not name or not name.strip():
        raise ValueError("recipe name required")
    rid = _uid("ur")
    conn.execute(
        """INSERT INTO user_recipes (recipe_id, user_id, name, tag_ids, note, created_at)
           VALUES (?,?,?,?,?,?)""",
        (rid, user_id, name.strip()[:120],
         json.dumps(tag_ids or [], ensure_ascii=False), note[:2000], int(time.time())))
    conn.commit()
    return rid


def list_recipes(conn, user_id=None, limit=100, offset=0):
    sql = "SELECT * FROM user_recipes WHERE 1=1"
    args = []
    if user_id:
        sql += " AND user_id=?"
        args.append(user_id)
    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["tag_ids"] = _safe_json(d.get("tag_ids"), [])
        out.append(d)
    return out


def get_recipe(conn, rid):
    r = conn.execute("SELECT * FROM user_recipes WHERE recipe_id=?", (rid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["tag_ids"] = _safe_json(d.get("tag_ids"), [])
    return d


def delete_recipe(conn, rid):
    conn.execute("DELETE FROM user_recipes WHERE recipe_id=?", (rid,))
    conn.commit()
