# -*- coding: utf-8 -*-
"""资产与一致性 v2 · 服务层（SPEC-DEV-002 T1）。

范围（第一版）：资产 → 造型 → 参考图组。场景俯视图/机位（C1/C3）不在本版，
因为它们需要图形编辑器，与「先让分镜页能选到角色」的目标无关。

规则：
  · 一个资产同时只允许一个默认造型（设新默认会取消旧的）
  · 参考图完成度 = 六类基础图（base/still/front/side/back/turnaround）覆盖数，
    这是 02 §4.2「参考图完整度」的来源；低于 4 视为不可直接生成
  · 造型名在同一资产内不可重复（否则「常服」两套，用户无法区分）
  · 软归档（status='archived'），不物理删除：已引用它的镜头会断链
"""
import secrets
import time

from common import ApiError

_ASSET_FIELDS = ("name", "type", "role_type", "summary", "rating", "status", "source", "note")
_LOOK_FIELDS = ("name", "costume", "hair", "accessory", "makeup", "consistency",
                "ep_from", "ep_to", "is_default", "status")

_ASSET_TYPES = ("role", "scene", "prop", "crowd", "portrait")
_RATINGS = ("S", "A", "B", "C")
_ASSET_STATUS = ("draft", "ready", "needs_fix", "archived")
_LOOK_STATUS = ("active", "disabled")
_ROLE_TYPES = ("protagonist", "supporting", "antagonist")

# 六类基础图：完成度就是这六项齐不齐
_CORE_REF_KINDS = ("base", "still", "front", "side", "back", "turnaround")
_ALL_REF_KINDS = _CORE_REF_KINDS + ("headless", "grid", "panorama")

_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int) -> str:
    out = []
    while n:
        n, r = divmod(n, 36)
        out.append(_B36[r])
    return "".join(reversed(out)) or "0"


def _uid(prefix: str) -> str:
    return "%s_%s%s" % (prefix, _b36(int(time.time() * 1000)), secrets.token_hex(2))


def _row(r) -> dict:
    return dict(r) if r is not None else None


# ---------------------------------------------------------------- 读

def list_assets(conn, project_id: str, asset_type: str = None) -> list:
    """项目资产列表，带造型数与参考图完成度（列表页一眼看出谁还不能用）。"""
    sql = "SELECT * FROM project_assets WHERE project_id=? AND status<>'archived'"
    args = [project_id]
    if asset_type:
        if asset_type not in _ASSET_TYPES:
            raise ApiError("INVALID_PARAMS", "非法资产类型: %s" % asset_type)
        sql += " AND type=?"
        args.append(asset_type)
    sql += " ORDER BY type, created_at"
    rows = conn.execute(sql, args).fetchall()

    out = []
    for r in rows:
        a = _row(r)
        a["look_count"] = conn.execute(
            "SELECT COUNT(*) FROM asset_looks WHERE asset_id=? AND status='active'", (a["asset_id"],)
        ).fetchone()[0]
        a["progress"] = _progress(conn, a["asset_id"])
        out.append(a)
    return out


def _progress(conn, asset_id: str, look_id: str = None) -> dict:
    """参考图完成度：只统计默认造型（或指定造型）的六类基础图。"""
    if look_id is None:
        look = conn.execute(
            "SELECT look_id FROM asset_looks WHERE asset_id=? AND status='active'"
            " ORDER BY is_default DESC, created_at LIMIT 1",
            (asset_id,),
        ).fetchone()
        look_id = look["look_id"] if look else None
    if look_id is None:
        return {"have": 0, "total": len(_CORE_REF_KINDS), "missing": list(_CORE_REF_KINDS)}

    kinds = {
        r[0] for r in conn.execute(
            "SELECT DISTINCT kind FROM asset_refs WHERE look_id=?", (look_id,)
        )
    }
    missing = [k for k in _CORE_REF_KINDS if k not in kinds]
    return {"have": len(_CORE_REF_KINDS) - len(missing), "total": len(_CORE_REF_KINDS), "missing": missing}


def get_asset(conn, asset_id: str) -> dict:
    """资产详情：造型集（含各自参考图完成度）+ 全部参考图 + 绑定的剧本角色。"""
    r = conn.execute("SELECT * FROM project_assets WHERE asset_id=?", (asset_id,)).fetchone()
    if r is None:
        raise ApiError("ASSET_NOT_FOUND")
    a = _row(r)

    looks = []
    for lr in conn.execute(
        "SELECT * FROM asset_looks WHERE asset_id=? ORDER BY is_default DESC, created_at",
        (asset_id,),
    ).fetchall():
        l = _row(lr)
        refs = [_row(x) for x in conn.execute(
            "SELECT * FROM asset_refs WHERE look_id=? ORDER BY created_at", (l["look_id"],)
        ).fetchall()]
        l["refs"] = refs
        l["progress"] = _progress(conn, asset_id, l["look_id"])
        looks.append(l)

    a["looks"] = looks
    a["look_count"] = len([l for l in looks if l["status"] == "active"])
    a["progress"] = _progress(conn, asset_id)
    # B2/B3/B4：详情一次带齐，前端不用再发三个请求
    a["expressions"] = list_sub(conn, asset_id, "expressions")
    a["poses"] = list_sub(conn, asset_id, "poses")
    a["signatures"] = list_sub(conn, asset_id, "signatures")
    # 反向查：哪些剧本角色绑了这个资产（资产详情里要知道「谁在用」）
    a["bound_characters"] = [
        {"character_id": x["character_id"], "name": x["name"]}
        for x in conn.execute(
            "SELECT character_id, name FROM script_characters WHERE asset_id=? AND status<>'dropped'",
            (asset_id,),
        ).fetchall()
    ]
    return a


# ---------------------------------------------------------------- 写

def create_asset(conn, project_id: str, fields: dict) -> dict:
    if not (fields.get("name") or "").strip():
        raise ApiError("MISSING_FIELD", "资产名不能为空")
    t = fields.get("type", "role")
    if t not in _ASSET_TYPES:
        raise ApiError("INVALID_PARAMS", "非法资产类型: %s" % t)

    vals = _clean(fields, _ASSET_FIELDS)
    vals.setdefault("type", t)
    vals["name"] = vals["name"].strip()
    cols = ["asset_id", "project_id"] + list(vals)
    args = [_uid("ast"), project_id] + list(vals.values())
    conn.execute(
        "INSERT INTO project_assets (%s) VALUES (%s)" % (", ".join(cols), ",".join("?" * len(cols))),
        args,
    )
    aid = args[0]
    # 角色默认给一套「常服」造型：空造型的资产在分镜里选不出任何东西
    if vals.get("type") == "role":
        create_look(conn, aid, {"name": "常服", "is_default": 1})
    return get_asset(conn, aid)


def patch_asset(conn, asset_id: str, fields: dict) -> dict:
    _must_exist(conn, asset_id)
    vals = _clean(fields, _ASSET_FIELDS)
    if "name" in vals:
        vals["name"] = vals["name"].strip()
        if not vals["name"]:
            raise ApiError("MISSING_FIELD", "资产名不能为空")
    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute(
            "UPDATE project_assets SET %s, updated_at=strftime('%%s','now') WHERE asset_id=?" % sets,
            list(vals.values()) + [asset_id],
        )
    return get_asset(conn, asset_id)


def create_look(conn, asset_id: str, fields: dict) -> dict:
    _must_exist(conn, asset_id)
    name = (fields.get("name") or "").strip()
    if not name:
        raise ApiError("MISSING_FIELD", "造型名不能为空")
    dup = conn.execute(
        "SELECT 1 FROM asset_looks WHERE asset_id=? AND name=? AND status='active'",
        (asset_id, name),
    ).fetchone()
    if dup:
        raise ApiError("INVALID_PARAMS", "这套造型已经存在：%s" % name)

    vals = _clean(fields, _LOOK_FIELDS)
    vals["name"] = name
    is_default = 1 if fields.get("is_default") else 0
    # 首个造型自动成为默认
    if conn.execute("SELECT COUNT(*) FROM asset_looks WHERE asset_id=?", (asset_id,)).fetchone()[0] == 0:
        is_default = 1
    vals["is_default"] = is_default

    cols = ["look_id", "asset_id"] + list(vals)
    args = [_uid("look"), asset_id] + list(vals.values())
    conn.execute(
        "INSERT INTO asset_looks (%s) VALUES (%s)" % (", ".join(cols), ",".join("?" * len(cols))),
        args,
    )
    if is_default:
        conn.execute(
            "UPDATE asset_looks SET is_default=0 WHERE asset_id=? AND look_id<>?", (asset_id, args[0])
        )
    return _look_detail(conn, args[0])


def patch_look(conn, look_id: str, fields: dict) -> dict:
    lr = conn.execute("SELECT * FROM asset_looks WHERE look_id=?", (look_id,)).fetchone()
    if lr is None:
        raise ApiError("LOOK_NOT_FOUND")
    look = _row(lr)

    vals = _clean(fields, _LOOK_FIELDS)
    if "name" in vals:
        vals["name"] = vals["name"].strip()
        if not vals["name"]:
            raise ApiError("MISSING_FIELD", "造型名不能为空")
        dup = conn.execute(
            "SELECT 1 FROM asset_looks WHERE asset_id=? AND name=? AND look_id<>? AND status='active'",
            (look["asset_id"], vals["name"], look_id),
        ).fetchone()
        if dup:
            raise ApiError("INVALID_PARAMS", "这套造型已经存在：%s" % vals["name"])

    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute(
            "UPDATE asset_looks SET %s, updated_at=strftime('%%s','now') WHERE look_id=?" % sets,
            list(vals.values()) + [look_id],
        )
    # 设为默认是排他的
    if fields.get("is_default"):
        conn.execute("UPDATE asset_looks SET is_default=0 WHERE asset_id=?", (look["asset_id"],))
        conn.execute("UPDATE asset_looks SET is_default=1 WHERE look_id=?", (look_id,))
    return _look_detail(conn, look_id)


def add_ref(conn, look_id: str, kind: str, file_path: str = "", locked: int = 0) -> dict:
    lr = conn.execute("SELECT * FROM asset_looks WHERE look_id=?", (look_id,)).fetchone()
    if lr is None:
        raise ApiError("LOOK_NOT_FOUND")
    if kind not in _ALL_REF_KINDS:
        raise ApiError("INVALID_PARAMS", "非法参考图类型: %s" % kind)
    look = _row(lr)
    # 同一造型同一图类只保留最新一张（重生成即替换，不堆历史垃圾）
    conn.execute("DELETE FROM asset_refs WHERE look_id=? AND kind=?", (look_id, kind))
    conn.execute(
        "INSERT INTO asset_refs (ref_id, asset_id, look_id, kind, file_path, locked)"
        " VALUES (?,?,?,?,?,?)",
        (_uid("ref"), look["asset_id"], look_id, kind, file_path, 1 if locked else 0),
    )
    return _look_detail(conn, look_id)


def _look_detail(conn, look_id: str) -> dict:
    r = conn.execute("SELECT * FROM asset_looks WHERE look_id=?", (look_id,)).fetchone()
    if r is None:
        raise ApiError("LOOK_NOT_FOUND")
    l = _row(r)
    l["refs"] = [_row(x) for x in conn.execute(
        "SELECT * FROM asset_refs WHERE look_id=? ORDER BY created_at", (look_id,)
    ).fetchall()]
    l["progress"] = _progress(conn, l["asset_id"], look_id)
    return l


def _must_exist(conn, asset_id: str) -> None:
    r = conn.execute("SELECT 1 FROM project_assets WHERE asset_id=?", (asset_id,)).fetchone()
    if r is None:
        raise ApiError("ASSET_NOT_FOUND")


def _clean(fields: dict, allowed: tuple) -> dict:
    out = {}
    for k in allowed:
        if k not in fields:
            continue
        v = fields[k]
        if k == "type" and v not in _ASSET_TYPES:
            raise ApiError("INVALID_PARAMS", "非法资产类型: %s" % v)
        if k == "rating" and v not in _RATINGS:
            raise ApiError("INVALID_PARAMS", "非法评级: %s" % v)
        if k == "status" and v not in _ASSET_STATUS:
            raise ApiError("INVALID_PARAMS", "非法资产状态: %s" % v)
        if k == "role_type" and v not in _ROLE_TYPES:
            raise ApiError("INVALID_PARAMS", "非法角色定位: %s" % v)
        out[k] = v
    return out


# ============================================================================
# B2/B3/B4：表情 / 姿态 / 签名特征
# 三张表结构相近，共用一套通用读写；字段白名单保证只写真实列。
# ============================================================================

_SUB_ENTITIES = {
    "expressions": {
        "table": "asset_expressions", "id": "expr_id", "prefix": "exp",
        "fields": ("name", "intensity", "ref_path", "note"),
    },
    "poses": {
        "table": "role_poses", "id": "pose_id", "prefix": "pos",
        "fields": ("name", "rig_preset", "ref_path", "fit_wide", "fit_medium", "fit_close", "note"),
    },
    "signatures": {
        "table": "asset_signatures", "id": "sig_id", "prefix": "sig",
        "fields": ("name", "location", "closeup_path", "required", "note"),
    },
}


def list_sub(conn, asset_id: str, kind: str) -> list:
    meta = _SUB_ENTITIES[kind]
    _must_exist(conn, asset_id)
    rows = conn.execute(
        "SELECT * FROM %s WHERE asset_id=? ORDER BY created_at" % meta["table"], (asset_id,)
    ).fetchall()
    return [_row(r) for r in rows]


def add_sub(conn, asset_id: str, kind: str, fields: dict) -> dict:
    meta = _SUB_ENTITIES[kind]
    _must_exist(conn, asset_id)
    name = (fields.get("name") or "").strip()
    if not name:
        raise ApiError("MISSING_FIELD", "名称不能为空")
    dup = conn.execute(
        "SELECT 1 FROM %s WHERE asset_id=? AND name=?" % meta["table"], (asset_id, name)
    ).fetchone()
    if dup:
        raise ApiError("INVALID_PARAMS", "已经有同名项：%s" % name)

    if kind == "poses" and not (fields.get("rig_preset") or fields.get("ref_path")):
        raise ApiError("MISSING_FIELD", "姿态要有骨骼预设或参考图，至少填一个")

    vals = {k: fields[k] for k in meta["fields"] if k in fields}
    vals["name"] = name
    cols = [meta["id"], "asset_id"] + list(vals)
    args = [_uid(meta["prefix"]), asset_id] + list(vals.values())
    conn.execute(
        "INSERT INTO %s (%s) VALUES (%s)"
        % (meta["table"], ", ".join(cols), ",".join("?" * len(cols))),
        args,
    )
    return _row(conn.execute(
        "SELECT * FROM %s WHERE %s=?" % (meta["table"], meta["id"]), (args[0],)
    ).fetchone())


def patch_sub(conn, item_id: str, kind: str, fields: dict) -> dict:
    meta = _SUB_ENTITIES[kind]
    row = conn.execute(
        "SELECT * FROM %s WHERE %s=?" % (meta["table"], meta["id"]), (item_id,)
    ).fetchone()
    if row is None:
        raise ApiError("SUB_ITEM_NOT_FOUND")

    vals = {k: fields[k] for k in meta["fields"] if k in fields}
    if "name" in vals:
        vals["name"] = vals["name"].strip()
        if not vals["name"]:
            raise ApiError("MISSING_FIELD", "名称不能为空")
        dup = conn.execute(
            "SELECT 1 FROM %s WHERE asset_id=? AND name=? AND %s<>?"
            % (meta["table"], meta["id"]), (row["asset_id"], vals["name"], item_id)
        ).fetchone()
        if dup:
            raise ApiError("INVALID_PARAMS", "已经有同名项：%s" % vals["name"])

    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute(
            "UPDATE %s SET %s, updated_at=strftime('%%s','now') WHERE %s=?"
            % (meta["table"], sets, meta["id"]),
            list(vals.values()) + [item_id],
        )
    return _row(conn.execute(
        "SELECT * FROM %s WHERE %s=?" % (meta["table"], meta["id"]), (item_id,)
    ).fetchone())


def remove_sub(conn, item_id: str, kind: str) -> dict:
    """物理删除：这些是设定条目，删除不影响已生成镜头的来源记录。"""
    meta = _SUB_ENTITIES[kind]
    row = conn.execute(
        "SELECT * FROM %s WHERE %s=?" % (meta["table"], meta["id"]), (item_id,)
    ).fetchone()
    if row is None:
        raise ApiError("SUB_ITEM_NOT_FOUND")
    conn.execute("DELETE FROM %s WHERE %s=?" % (meta["table"], meta["id"]), (item_id,))
    return _row(row)


# ---------------------------------------------------------------- 资产 → 剧本角色

def bind_to_script_character(conn, asset_id: str) -> dict:
    """把角色资产挂到剧本角色表（script_characters）。

    为什么需要这个：02 的资产是「要生成的形象」，01 的 script_characters 是「叙事里的角色」，
    分镜页「加出场角色」读的是后者。没有这层绑定，资产建得再全，分镜也选不到人。
    已绑定则直接返回，不重复建。
    """
    a = conn.execute("SELECT * FROM project_assets WHERE asset_id=?", (asset_id,)).fetchone()
    if a is None:
        raise ApiError("ASSET_NOT_FOUND")
    if a["type"] != "role":
        raise ApiError("INVALID_PARAMS", "只有角色资产能挂到剧本角色")

    existing = conn.execute(
        "SELECT character_id, name, asset_id FROM script_characters"
        " WHERE asset_id=? AND status<>'dropped'", (asset_id,)
    ).fetchone()
    if existing is not None:
        return {"created": False, "character": _row(existing)}

    # 同名剧本角色已存在（用户之前手建的）→ 直接绑定，不再建重名
    same_name = conn.execute(
        "SELECT character_id, name, asset_id FROM script_characters"
        " WHERE project_id=? AND name=? AND status<>'dropped'",
        (a["project_id"], a["name"]),
    ).fetchone()
    if same_name is not None:
        conn.execute("UPDATE script_characters SET asset_id=? WHERE character_id=?",
                     (asset_id, same_name["character_id"]))
        return {"created": False, "character": {
            "character_id": same_name["character_id"],
            "name": same_name["name"],
            "asset_id": asset_id,
        }}

    cid = _uid("ch")
    conn.execute(
        "INSERT INTO script_characters (character_id, project_id, name, summary, asset_id)"
        " VALUES (?,?,?,?,?)",
        (cid, a["project_id"], a["name"], a["summary"], asset_id),
    )
    return {"created": True, "character": {
        "character_id": cid, "name": a["name"], "asset_id": asset_id,
    }}
