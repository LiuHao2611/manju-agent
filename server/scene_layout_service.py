# -*- coding: utf-8 -*-
"""场景空间布局与机位 v2 · 服务层（SPEC-DEV-002 C1/C3）。

设计边界：
- 一个场景资产可有多张布局（主布局/改场版），但当前只用第一张作为默认
- 坐标 0..1 归一化存真实列（不塞 JSON blob）：画布缩放、换分辨率都不丢位置
- C3 机位可被 03 分镜直接引用：shot.camera_pos 存的是机位**名字**，
  导演台按名字到本模块查真实坐标/朝向，不再用按索引硬编码的假位置

不变量：
- 删除布局会级联删标记与机位（FK ON DELETE 未声明，这里显式处理）
- 坐标必须落在 0..1，越界拒绝（否则画布上找不到）
"""
import secrets
import time

from common import ApiError

_LAYOUT_FIELDS = ("name", "width_m", "height_m", "note")
_MARK_FIELDS = ("kind", "name", "x", "y", "w", "h", "immutable", "note")
_SPOT_FIELDS = ("name", "x", "y", "angle", "shot_size", "ref_path", "note")

_MARK_KINDS = ("door", "window", "furniture", "prop", "stand", "wall")
_SHOT_SIZES = ("extreme_wide", "wide", "medium", "medium_close",
               "close", "extreme_close", "ots", "pov")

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


def _asset_guard(conn, asset_id: str):
    a = conn.execute(
        "SELECT * FROM project_assets WHERE asset_id=? AND type='scene'", (asset_id,)
    ).fetchone()
    if a is None:
        raise ApiError("INVALID_PARAMS", "场景资产不存在")
    return _row(a)


def _layout_guard(conn, layout_id: str):
    l = conn.execute("SELECT * FROM scene_layouts WHERE layout_id=?", (layout_id,)).fetchone()
    if l is None:
        raise ApiError("LAYOUT_NOT_FOUND")
    return _row(l)


# ---------------------------------------------------------------- 读

def get_layout(conn, asset_id: str) -> dict:
    """场景资产的完整布局：标记 + 机位。没有布局时返回空壳，前端可直接画。"""
    _asset_guard(conn, asset_id)
    rows = conn.execute(
        "SELECT * FROM scene_layouts WHERE asset_id=? ORDER BY created_at LIMIT 1", (asset_id,)
    ).fetchall()
    if not rows:
        return {"asset_id": asset_id, "layout_id": None, "name": "主布局",
                "width_m": None, "height_m": None, "marks": [], "spots": []}

    lay = _row(rows[0])
    lay["marks"] = [_row(r) for r in conn.execute(
        "SELECT * FROM layout_marks WHERE layout_id=? ORDER BY kind, name", (lay["layout_id"],)
    ).fetchall()]
    lay["spots"] = [_row(r) for r in conn.execute(
        "SELECT * FROM camera_spots WHERE layout_id=? ORDER BY name", (lay["layout_id"],)
    ).fetchall()]
    return lay


def resolve_spot(conn, asset_id: str, spot_name: str) -> dict:
    """03 导演台按机位名字反查真实坐标；找不到时返回 None 让前端回退到示意位置。"""
    if not spot_name:
        return None
    lay = conn.execute(
        "SELECT * FROM scene_layouts WHERE asset_id=? ORDER BY created_at LIMIT 1", (asset_id,)
    ).fetchone()
    if lay is None:
        return None
    s = conn.execute(
        "SELECT * FROM camera_spots WHERE layout_id=? AND name=?",
        (lay["layout_id"], spot_name),
    ).fetchone()
    return _row(s)


# ---------------------------------------------------------------- 写

def save_layout(conn, asset_id: str, fields: dict) -> dict:
    """首次调用建布局，之后更新尺寸与备注（幂等）。"""
    _asset_guard(conn, asset_id)
    existing = conn.execute(
        "SELECT * FROM scene_layouts WHERE asset_id=? ORDER BY created_at LIMIT 1", (asset_id,)
    ).fetchone()
    vals = _clean(fields, _LAYOUT_FIELDS)
    for k in ("width_m", "height_m"):
        if k in vals and vals[k] is not None:
            vals[k] = float(vals[k])
            if vals[k] <= 0:
                raise ApiError("INVALID_PARAMS", "空间尺寸必须大于 0")

    if existing is None:
        vals.setdefault("name", "主布局")
        cols = ["layout_id", "asset_id"] + list(vals)
        args = [_uid("lay"), asset_id] + list(vals.values())
        conn.execute(
            "INSERT INTO scene_layouts (%s) VALUES (%s)"
            % (", ".join(cols), ",".join("?" * len(cols))), args
        )
        layout_id = args[0]
    else:
        layout_id = existing["layout_id"]
        if vals:
            sets = ", ".join("%s=?" % k for k in vals)
            conn.execute(
                "UPDATE scene_layouts SET %s, updated_at=strftime('%%s','now') WHERE layout_id=?"
                % sets, list(vals.values()) + [layout_id]
            )
    return get_layout(conn, asset_id)


def add_mark(conn, asset_id: str, fields: dict) -> dict:
    lay = _layout_guard_first(conn, asset_id)
    vals = _clean(fields, _MARK_FIELDS)
    if not (vals.get("name") or "").strip():
        raise ApiError("MISSING_FIELD", "标记要起名")
    kind = vals.get("kind", "furniture")
    if kind not in _MARK_KINDS:
        raise ApiError("INVALID_PARAMS", "非法标记类型: %s" % kind)
    x, y = _xy(vals)
    vals["kind"] = kind
    vals["name"] = vals["name"].strip()
    vals["x"], vals["y"] = x, y

    cols = ["mark_id", "layout_id"] + list(vals)
    args = [_uid("mk"), lay["layout_id"]] + list(vals.values())
    conn.execute(
        "INSERT INTO layout_marks (%s) VALUES (%s)"
        % (", ".join(cols), ",".join("?" * len(cols))), args
    )
    return get_layout(conn, asset_id)


def patch_mark(conn, mark_id: str, fields: dict) -> dict:
    m = conn.execute("SELECT * FROM layout_marks WHERE mark_id=?", (mark_id,)).fetchone()
    if m is None:
        raise ApiError("MARK_NOT_FOUND")
    vals = _clean(fields, _MARK_FIELDS)
    x, y = _xy(vals, current=(m["x"], m["y"]))
    vals["x"], vals["y"] = x, y
    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute("UPDATE layout_marks SET %s WHERE mark_id=?" % sets,
                     list(vals.values()) + [mark_id])
    lay = conn.execute("SELECT asset_id FROM scene_layouts WHERE layout_id=?",
                       (m["layout_id"],)).fetchone()
    return get_layout(conn, lay["asset_id"])


def remove_mark(conn, mark_id: str) -> dict:
    m = conn.execute("SELECT * FROM layout_marks WHERE mark_id=?", (mark_id,)).fetchone()
    if m is None:
        raise ApiError("MARK_NOT_FOUND")
    if m["immutable"]:
        raise ApiError("IMMUTABLE_MARK", "门窗/墙等固定元素不能删除，只能改位置")
    conn.execute("DELETE FROM layout_marks WHERE mark_id=?", (mark_id,))
    lay = conn.execute("SELECT asset_id FROM scene_layouts WHERE layout_id=?",
                       (m["layout_id"],)).fetchone()
    return get_layout(conn, lay["asset_id"])


def add_spot(conn, asset_id: str, fields: dict) -> dict:
    lay = _layout_guard_first(conn, asset_id)
    vals = _clean(fields, _SPOT_FIELDS)
    if not (vals.get("name") or "").strip():
        raise ApiError("MISSING_FIELD", "机位要起名")
    dup = conn.execute(
        "SELECT 1 FROM camera_spots WHERE layout_id=? AND name=?",
        (lay["layout_id"], vals["name"].strip()),
    ).fetchone()
    if dup:
        raise ApiError("INVALID_PARAMS", "已有同名机位")
    x, y = _xy(vals)
    vals["name"] = vals["name"].strip()
    vals["x"], vals["y"] = x, y
    vals.setdefault("angle", 0)

    cols = ["spot_id", "layout_id"] + list(vals)
    args = [_uid("cam"), lay["layout_id"]] + list(vals.values())
    conn.execute(
        "INSERT INTO camera_spots (%s) VALUES (%s)"
        % (", ".join(cols), ",".join("?" * len(cols))), args
    )
    return get_layout(conn, asset_id)


def patch_spot(conn, spot_id: str, fields: dict) -> dict:
    s = conn.execute("SELECT * FROM camera_spots WHERE spot_id=?", (spot_id,)).fetchone()
    if s is None:
        raise ApiError("SPOT_NOT_FOUND")
    vals = _clean(fields, _SPOT_FIELDS)
    x, y = _xy(vals, current=(s["x"], s["y"]))
    vals["x"], vals["y"] = x, y
    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute(
            "UPDATE camera_spots SET %s, updated_at=strftime('%%s','now') WHERE spot_id=?"
            % sets, list(vals.values()) + [spot_id]
        )
    lay = conn.execute("SELECT asset_id FROM scene_layouts WHERE layout_id=?",
                       (s["layout_id"],)).fetchone()
    return get_layout(conn, lay["asset_id"])


def remove_spot(conn, spot_id: str) -> dict:
    s = conn.execute("SELECT * FROM camera_spots WHERE spot_id=?", (spot_id,)).fetchone()
    if s is None:
        raise ApiError("SPOT_NOT_FOUND")
    conn.execute("DELETE FROM camera_spots WHERE spot_id=?", (spot_id,))
    lay = conn.execute("SELECT asset_id FROM scene_layouts WHERE layout_id=?",
                       (s["layout_id"],)).fetchone()
    return get_layout(conn, lay["asset_id"])


# ---------------------------------------------------------------- 内部

def _layout_guard_first(conn, asset_id: str) -> dict:
    _asset_guard(conn, asset_id)
    row = conn.execute(
        "SELECT * FROM scene_layouts WHERE asset_id=? ORDER BY created_at LIMIT 1", (asset_id,)
    ).fetchone()
    if row is None:
        row_id = _uid("lay")
        conn.execute(
            "INSERT INTO scene_layouts (layout_id, asset_id, name) VALUES (?,?,?)",
            (row_id, asset_id, "主布局")
        )
        row = conn.execute("SELECT * FROM scene_layouts WHERE layout_id=?", (row_id,)).fetchone()
    return _row(row)


def _xy(vals: dict, current=None) -> tuple:
    # current 是 sqlite3.Row，不能用整数下标；显式按列名取
    cur = {"x": current[0], "y": current[1]} if current else {}
    def one(k):
        v = vals.get(k, cur.get(k, 0.5))
        if v is None:
            v = 0.5
        v = float(v)
        if v < 0 or v > 1:
            raise ApiError("INVALID_PARAMS", "坐标必须在 0..1 之间")
        return v
    return one("x"), one("y")


def _clean(fields: dict, allowed: tuple) -> dict:
    out = {}
    for k in allowed:
        if k not in fields:
            continue
        v = fields[k]
        if k == "shot_size" and v not in _SHOT_SIZES:
            raise ApiError("INVALID_PARAMS", "非法景别: %s" % v)
        if k == "kind" and v not in _MARK_KINDS:
            raise ApiError("INVALID_PARAMS", "非法标记类型: %s" % v)
        out[k] = v
    return out
