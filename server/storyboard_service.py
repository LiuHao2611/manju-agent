# -*- coding: utf-8 -*-
"""分镜与导演控制 v2 · 服务层（SPEC-DEV-003 T1）。

边界：只做「镜」这一层的读写与规则校验。场与台词归 script_service（01 模块），
生成与质检归 04 模块。旧 shots 表（挂 segments）属废弃结构，本文件不读不写。

规则来源（docs/design/03_分镜与导演控制模块.md §7）：
  · 所属集锁定 → 一切写操作拒绝（SCRIPT_LOCKED）
  · 镜号连续，新增自动排到末尾
  · 出场角色走关联表，不把 id 列表塞进 TEXT
  · 软删除（status='dropped'），删除要能取回快照
"""
import secrets
import time

from common import ApiError

# 允许由外部写入的列（其余列如 created_at/shot_id 一律忽略，防越权写）
_SHOT_FIELDS = (
    "purpose", "duration_ms", "line_id", "mood",
    "shot_size", "composition", "focal_length", "dof", "lighting",
    "camera_move", "move_dir", "camera_pos",
    "scene_variant", "ref_count",
    "model_name", "seed", "strength", "cost_est",
    "qc_status", "qc_note", "status", "note",
)

_SHOT_SIZE_SET = (
    "extreme_wide", "wide", "medium", "medium_close",
    "close", "extreme_close", "ots", "pov",
)
_CAMERA_MOVE_SET = (
    "fixed", "pan", "tilt", "dolly", "track", "handheld", "crane", "zoom",
)
_QC_SET = ("pending", "pass", "warn", "fail")
_SHOT_STATUS_SET = ("draft", "ready", "generating", "done", "dropped")

_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int) -> str:
    out = []
    while n:
        n, r = divmod(n, 36)
        out.append(_B36[r])
    return "".join(reversed(out)) or "0"


def _uid(prefix: str) -> str:
    # 与 script_service 同款：时间戳 base36 + 随机后缀，可排序且不撞
    return "%s_%s%s" % (prefix, _b36(int(time.time() * 1000)), secrets.token_hex(2))


def _row(r) -> dict:
    return dict(r) if r is not None else None


# ---------------------------------------------------------------- 守卫

def _scene_guard(conn, scene_id: str) -> dict:
    """校验：场存在、未废弃、所属集未锁定。返回场行。"""
    sc = conn.execute(
        "SELECT * FROM script_scenes WHERE scene_id=?", (scene_id,)
    ).fetchone()
    if sc is None or sc["status"] == "dropped":
        raise ApiError("SCRIPT_SCENE_NOT_FOUND")
    ep = conn.execute(
        "SELECT locked FROM script_episodes WHERE episode_id=?", (sc["episode_id"],)
    ).fetchone()
    if ep is not None and ep["locked"]:
        raise ApiError("SCRIPT_LOCKED", "所属集已锁定，分镜不可改")
    return _row(sc)


def _load_shot(conn, shot_id: str, include_dropped: bool = False) -> dict:
    r = conn.execute(
        "SELECT * FROM script_shots WHERE shot_id=?", (shot_id,)
    ).fetchone()
    if r is None or (r["status"] == "dropped" and not include_dropped):
        raise ApiError("SCRIPT_SHOT_NOT_FOUND")
    return _row(r)


# ---------------------------------------------------------------- 出场角色

def _characters_of(conn, shot_ids: list) -> dict:
    """一次查出多镜的出场角色，避免逐镜 N+1。"""
    if not shot_ids:
        return {}
    ph = ",".join("?" * len(shot_ids))
    rows = conn.execute(
        "SELECT sc.shot_id, sc.character_id, sc.costume_id, sc.expression, sc.pose,"
        "       ch.name AS character_name"
        " FROM script_shot_characters sc"
        " JOIN script_characters ch ON ch.character_id = sc.character_id"
        " WHERE sc.shot_id IN (%s)"
        " ORDER BY ch.name" % ph,
        shot_ids,
    ).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["shot_id"], []).append(_row(r))
    return out


def _set_characters(conn, shot_id: str, items: list) -> None:
    """整体替换某镜的出场角色。items: [{character_id, costume_id?, expression?, pose?}]"""
    conn.execute("DELETE FROM script_shot_characters WHERE shot_id=?", (shot_id,))
    for it in items or []:
        cid = (it or {}).get("character_id")
        if not cid:
            continue
        exists = conn.execute(
            "SELECT 1 FROM script_characters WHERE character_id=?", (cid,)
        ).fetchone()
        if exists is None:
            raise ApiError("INVALID_PARAMS", "出场角色不存在: %s" % cid)
        conn.execute(
            "INSERT INTO script_shot_characters"
            " (shot_id, character_id, costume_id, expression, pose) VALUES (?,?,?,?,?)",
            (shot_id, cid, it.get("costume_id"), it.get("expression"), it.get("pose")),
        )


# ---------------------------------------------------------------- 读

def list_shots(conn, scene_id: str) -> list:
    """某场的分镜列表（按镜号升序，含出场角色）。"""
    _scene_guard_readonly(conn, scene_id)
    rows = conn.execute(
        'SELECT * FROM script_shots WHERE scene_id=? AND status<>\'dropped\' ORDER BY "index"',
        (scene_id,),
    ).fetchall()
    shots = [_row(r) for r in rows]
    chars = _characters_of(conn, [s["shot_id"] for s in shots])
    for s in shots:
        s["characters"] = chars.get(s["shot_id"], [])
    return shots


def _scene_guard_readonly(conn, scene_id: str) -> dict:
    """读守卫：只校验场存在（锁定项目也要能看分镜）。"""
    sc = conn.execute(
        "SELECT * FROM script_scenes WHERE scene_id=?", (scene_id,)
    ).fetchone()
    if sc is None or sc["status"] == "dropped":
        raise ApiError("SCRIPT_SCENE_NOT_FOUND")
    return _row(sc)


# ---------------------------------------------------------------- 写

def create_shot(conn, scene_id: str, fields: dict) -> dict:
    _scene_guard(conn, scene_id)
    r = conn.execute(
        'SELECT MAX("index") FROM script_shots WHERE scene_id=?', (scene_id,)
    ).fetchone()
    nxt = (r[0] or 0) + 1

    vals = _clean_fields(fields)
    cols = ["shot_id", "scene_id", '"index"'] + [k for k in vals]
    args = [_uid("sht"), scene_id, nxt] + [vals[k] for k in vals]
    conn.execute(
        "INSERT INTO script_shots (%s) VALUES (%s)"
        % (", ".join(cols), ",".join("?" * len(cols))),
        args,
    )
    shot_id = args[0]
    if fields.get("characters") is not None:
        _set_characters(conn, shot_id, fields["characters"])
    return _detail(conn, shot_id)


def batch_create(conn, scene_id: str, count: int, template: dict = None) -> list:
    """宫格批产：按模板连续建 N 镜（每镜仍可单独改）。"""
    _scene_guard(conn, scene_id)
    n = max(1, min(int(count or 1), 50))
    template = template or {}
    out = []
    for _ in range(n):
        out.append(create_shot(conn, scene_id, dict(template)))
    return out


def patch_shot(conn, shot_id: str, fields: dict) -> dict:
    shot = _load_shot(conn, shot_id)
    _scene_guard(conn, shot["scene_id"])

    if shot["locked"]:
        unlock = set(fields) == {"locked"} and fields["locked"] in (0, False)
        if not unlock:
            raise ApiError("SCRIPT_LOCKED", "这一镜已锁定，仅允许解锁")

    if "locked" in fields and "locked" not in _SHOT_FIELDS:
        sets, vals = ['locked=?'], [1 if fields["locked"] else 0]
    else:
        sets, vals = [], []

    vals_map = _clean_fields(fields)
    for k, v in vals_map.items():
        sets.append("%s=?" % k)
        vals.append(v)

    if sets:
        vals.append(shot_id)
        conn.execute(
            "UPDATE script_shots SET %s, updated_at=strftime('%%s','now')"
            " WHERE shot_id=?" % ", ".join(sets),
            vals,
        )
    if fields.get("characters") is not None:
        _set_characters(conn, shot_id, fields["characters"])
    return _detail(conn, shot_id)


def drop_shot(conn, shot_id: str, reason: str = "") -> dict:
    shot = _load_shot(conn, shot_id)
    _scene_guard(conn, shot["scene_id"])
    conn.execute(
        "UPDATE script_shots SET status='dropped', note=COALESCE(NULLIF(?,''), note),"
        " updated_at=strftime('%%s','now') WHERE shot_id=?",
        (reason, shot_id),
    )
    return _detail(conn, shot_id, include_dropped=True)


def reorder_shots(conn, scene_id: str, ordered_ids: list) -> dict:
    _scene_guard(conn, scene_id)
    rows = conn.execute(
        'SELECT shot_id FROM script_shots WHERE scene_id=? AND status<>\'dropped\'',
        (scene_id,),
    ).fetchall()
    current = [r["shot_id"] for r in rows]
    given = [i for i in (ordered_ids or []) if i in current]
    if len(given) != len(current):
        raise ApiError("INVALID_PARAMS", "排序清单必须覆盖该场全部有效镜")
    for pos, sid in enumerate(given, start=1):
        conn.execute('UPDATE script_shots SET "index"=? WHERE shot_id=?', (pos, sid))
    return {"scene_id": scene_id, "ordered": given}


# ---------------------------------------------------------------- 内部

def _clean_fields(fields: dict) -> dict:
    """只保留白名单列并校验枚举，避免越权写与脏值。"""
    out = {}
    for k in _SHOT_FIELDS:
        if k not in fields:
            continue
        v = fields[k]
        if k == "shot_size" and v not in _SHOT_SIZE_SET:
            raise ApiError("INVALID_PARAMS", "非法景别: %s" % v)
        if k == "camera_move" and v not in _CAMERA_MOVE_SET:
            raise ApiError("INVALID_PARAMS", "非法运镜: %s" % v)
        if k == "qc_status" and v not in _QC_SET:
            raise ApiError("INVALID_PARAMS", "非法质检状态: %s" % v)
        if k == "status" and v not in _SHOT_STATUS_SET:
            raise ApiError("INVALID_PARAMS", "非法镜状态: %s" % v)
        if k == "duration_ms":
            v = int(v)
            if v <= 0:
                raise ApiError("INVALID_PARAMS", "时长必须大于 0")
        out[k] = v
    return out


def _detail(conn, shot_id: str, include_dropped: bool = False) -> dict:
    shot = _load_shot(conn, shot_id, include_dropped=include_dropped)
    shot["characters"] = _characters_of(conn, [shot_id]).get(shot_id, [])
    return shot


def scene_stats(conn, scene_id: str) -> dict:
    """场级汇总：镜数、总时长、成本、质检分布。前端预检条与检查器共用。"""
    rows = conn.execute(
        "SELECT duration_ms, cost_est, qc_status FROM script_shots"
        " WHERE scene_id=? AND status<>'dropped'",
        (scene_id,),
    ).fetchall()
    total_ms = sum(r["duration_ms"] or 0 for r in rows)
    return {
        "shot_count": len(rows),
        "total_ms": total_ms,
        "cost_est": round(sum(r["cost_est"] or 0 for r in rows), 2),
        "qc": {
            k: sum(1 for r in rows if r["qc_status"] == k)
            for k in _QC_SET
        },
    }
