# -*- coding: utf-8 -*-
"""生成中心 v2 · 服务层（SPEC-DEV-004 T1）。

硬规则（docs/design/04 §7 + 用户长期红线）：
  · **绝不自动调用模型**。本层只做配方准备、成本预估、人工确认与状态记录；
    真实生成仍由用户在既有链路上手动触发。
  · 未人工确认（status='draft'）不得进入 queued/running。
  · 失败与重试同样计入成本：每次尝试写一条 gen_cost_records。
  · 配方在确认那一刻快照锁死，之后改造型/机位不影响已提交任务。
"""
import secrets
import time

from common import ApiError

_TASK_FIELDS = (
    "model_name", "shot_size", "camera_move", "camera_pos", "focal_length", "seed",
    "cost_est", "priority",
)

# 状态机：只允许这些迁移，任何跨越都拒绝
_ALLOWED = {
    "draft": ("confirmed", "cancelled"),
    "confirmed": ("queued", "cancelled"),
    "queued": ("running", "cancelled"),
    "running": ("qc", "failed", "needs_human"),
    "qc": ("done", "needs_human", "running"),
    "failed": ("queued", "cancelled"),   # 重试：回到排队，且必须重新确认成本
    "needs_human": ("confirmed", "cancelled"),
    "done": (),
    "cancelled": (),
}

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

def list_tasks(conn, project_id: str, status: str = None) -> list:
    sql = "SELECT * FROM shot_generation_tasks WHERE project_id=?"
    args = [project_id]
    if status:
        if status not in _ALLOWED:
            raise ApiError("INVALID_PARAMS", "非法任务状态: %s" % status)
        sql += " AND status=?"
        args.append(status)
    # 待操作的排前面：确认完一条不该让它沉到底部「消失」。
    # CASE 表达式给出优先级，同事内再按创建时间倒序。
    sql += (" ORDER BY CASE status"
            " WHEN 'draft' THEN 0 WHEN 'running' THEN 1 WHEN 'qc' THEN 2"
            " WHEN 'confirmed' THEN 3 WHEN 'queued' THEN 4"
            " WHEN 'failed' THEN 5 WHEN 'needs_human' THEN 5"
            " ELSE 9 END, created_at DESC")
    rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        t = _row(r)
        t["cost_total"] = round(
            (t["cost_spent"] or 0), 2
        )
        out.append(t)
    return out


def get_task(conn, task_id: str) -> dict:
    r = conn.execute(
        "SELECT * FROM shot_generation_tasks WHERE task_id=?", (task_id,)
    ).fetchone()
    if r is None:
        raise ApiError("GEN_TASK_NOT_FOUND")
    t = _row(r)
    t["cost_records"] = [_row(x) for x in conn.execute(
        "SELECT * FROM gen_cost_records WHERE task_id=? ORDER BY created_at", (task_id,)
    ).fetchall()]
    return t


# ---------------------------------------------------------------- 提交前预览（不写库）

def prepare_batch(conn, project_id: str, shot_ids: list, model_name: str = None) -> dict:
    """提交前确认面板的数据源。纯读，不创建任务、不调用模型。"""
    if not shot_ids:
        raise ApiError("MISSING_FIELD", "至少选一个镜头")

    shots = []
    for sid in shot_ids:
        sh = conn.execute(
            'SELECT * FROM script_shots WHERE shot_id=? AND status<>\'dropped\'', (sid,)
        ).fetchone()
        if sh is None:
            raise ApiError("SCRIPT_SHOT_NOT_FOUND")
        # 所属项目校验：防止跨项目提交（一次 JOIN 直接判定，不逐层查）
        ok_proj = conn.execute(
            "SELECT 1 FROM script_scenes c"
            " JOIN script_episodes e ON c.episode_id=e.episode_id"
            " JOIN script_seasons s ON e.season_id=s.season_id"
            " WHERE c.scene_id=? AND s.project_id=?", (sh["scene_id"], project_id)
        ).fetchone()
        if ok_proj is None:
            raise ApiError("INVALID_PARAMS", "镜头不属于这个项目")

        # 同一镜已有未完成任务 → 提示，不重复排队
        existing = conn.execute(
            "SELECT task_id, status FROM shot_generation_tasks WHERE shot_id=?"
            " AND status NOT IN ('done','cancelled')", (sid,)
        ).fetchone()

        est = _estimate_cost(sh, model_name)
        shots.append({
            "shot_id": sid,
            "index": sh["index"],
            "duration_ms": sh["duration_ms"],
            "shot_size": sh["shot_size"],
            "camera_move": sh["camera_move"],
            "camera_pos": sh["camera_pos"],
            "qc_status": sh["qc_status"],
            "model_name": model_name or "seedance-2.0-mini",
            "cost_est": est,
            "existing_task": _row(existing) if existing else None,
            "recipe_summary": _recipe_summary(sh),
        })

    total = round(sum(s["cost_est"] for s in shots), 2)
    spent = round(sum(
        r[0] or 0 for r in conn.execute(
            "SELECT cost_spent FROM shot_generation_tasks WHERE project_id=?", (project_id,)
        ).fetchall()
    ), 2)

    return {
        "project_id": project_id,
        "shots": shots,
        "summary": {
            "shot_count": len(shots),
            "total_duration_ms": sum(s["duration_ms"] for s in shots),
            "cost_est": total,
            "cost_worst": round(total * 2.2, 2),  # 含重试的最坏情况
            "cost_spent_this_month": spent,
            "over_threshold": (total + spent) > 100,
        },
        "qc_checks": [
            {"key": "signature", "label": "签名特征是否齐备"},
            {"key": "ref", "label": "参考图完成度"},
            {"key": "duration", "label": "时长与分镜一致"},
        ],
        "notice": "确认前不会产生任何模型调用；确认后只进入排队，由你手动触发生成。",
    }


def _estimate_cost(shot: dict, model_name: str = None) -> float:
    """粗估：按时长与参考图数量。真实成本以手动生成后的成本记录为准。"""
    base = (shot["duration_ms"] or 3000) / 1000 * 0.6
    return round(base, 2)


# 内部枚举值 → 玩家能读懂的中文（沉浸感红线：界面不出现开发向术语）
_SIZE_ZH = {
    "extreme_wide": "大远景", "wide": "远景", "medium": "中景",
    "medium_close": "中近景", "close": "近景", "extreme_close": "特写",
    "ots": "过肩", "pov": "主观",
}
_MOVE_ZH = {
    "fixed": "固定", "pan": "摇", "tilt": "俯仰", "dolly": "推拉",
    "track": "跟", "handheld": "手持", "crane": "升降", "zoom": "变焦",
}


def _recipe_summary(shot: dict) -> str:
    parts = []
    if shot["shot_size"]:
        parts.append(_SIZE_ZH.get(shot["shot_size"], shot["shot_size"]))
    if shot["camera_move"]:
        parts.append(_MOVE_ZH.get(shot["camera_move"], shot["camera_move"]))
    if shot["camera_pos"]:
        parts.append(shot["camera_pos"])
    return " · ".join(parts) if parts else "尚未设定画面"


# ---------------------------------------------------------------- 写

def create_draft(conn, project_id: str, shot_id: str, fields: dict, user: str = "") -> dict:
    """创建草稿（待确认）。这是唯一允许自动创建的入口，且只到 draft 为止。"""
    sh = conn.execute("SELECT * FROM script_shots WHERE shot_id=?", (shot_id,)).fetchone()
    if sh is None:
        raise ApiError("SCRIPT_SHOT_NOT_FOUND")

    vals = {k: fields[k] for k in _TASK_FIELDS if k in fields}
    vals.setdefault("model_name", "seedance-2.0-mini")
    vals.setdefault("shot_size", sh["shot_size"])
    vals.setdefault("camera_move", sh["camera_move"])
    vals.setdefault("camera_pos", sh["camera_pos"])
    vals.setdefault("focal_length", sh["focal_length"])
    vals.setdefault("cost_est", _estimate_cost(_row(sh), vals["model_name"]))

    cols = ["task_id", "shot_id", "project_id", "recipe_snapshot"] + list(vals)
    args = [_uid("gt"), shot_id, project_id, _recipe_summary(_row(sh))] + list(vals.values())
    conn.execute(
        "INSERT INTO shot_generation_tasks (%s) VALUES (%s)"
        % (", ".join(cols), ",".join("?" * len(cols))), args
    )
    return get_task(conn, args[0])


def confirm_task(conn, task_id: str, user: str = "") -> dict:
    """人工确认。确认后只进入 confirmed，绝不自动进入 queued/running。"""
    t = get_task(conn, task_id)
    if t["status"] != "draft":
        raise ApiError("INVALID_STATE", "只有待确认的任务能确认")
    conn.execute(
        "UPDATE shot_generation_tasks SET status='confirmed', confirmed_at=strftime('%%s','now'),"
        " confirmed_by=?, updated_at=strftime('%%s','now') WHERE task_id=?",
        (user or "local", task_id),
    )
    return get_task(conn, task_id)


def transition(conn, task_id: str, to: str, reason: str = "") -> dict:
    """状态流转。只能沿状态机前进一步；不在此函数里触发任何模型调用。"""
    t = get_task(conn, task_id)
    frm = t["status"]
    if to not in _ALLOWED.get(frm, ()):
        raise ApiError("INVALID_STATE", "不能从「%s」切到「%s」" % (frm, to))
    if to == "failed" and not reason:
        raise ApiError("MISSING_FIELD", "失败要写原因")

    sets = ["status=?", "updated_at=strftime('%%s','now')"]
    vals = [to]
    if to == "failed":
        sets.append("fail_reason=?")
        vals.append(reason)
    if to == "queued":
        sets.append("submitted_at=strftime('%%s','now')")
    vals.append(task_id)
    conn.execute(
        "UPDATE shot_generation_tasks SET %s WHERE task_id=?" % ", ".join(sets), vals
    )
    return get_task(conn, task_id)


def record_cost(conn, task_id: str, amount: float, is_failed: bool = False, note: str = "") -> dict:
    """成本记录：失败与重试同样计入（04 §7 硬规则）。"""
    t = get_task(conn, task_id)
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise ApiError("INVALID_PARAMS", "成本必须大于 0")
    conn.execute(
        "INSERT INTO gen_cost_records (cost_id, task_id, shot_id, model_name, amount, is_failed, note)"
        " VALUES (?,?,?,?,?,?,?)",
        (_uid("cost"), task_id, t["shot_id"], t["model_name"], float(amount),
         1 if is_failed else 0, note),
    )
    conn.execute(
        "UPDATE shot_generation_tasks SET cost_spent=cost_spent+?,"
        " updated_at=strftime('%%s','now') WHERE task_id=?", (float(amount), task_id)
    )
    return get_task(conn, task_id)


def retry_task(conn, task_id: str, user: str = "") -> dict:
    """重试：回到 confirmed 待人工再次确认，绝不直接排队。"""
    t = get_task(conn, task_id)
    if t["status"] not in ("failed", "needs_human", "cancelled"):
        raise ApiError("INVALID_STATE", "只有失败/需人工/已取消的任务能重试")
    conn.execute(
        "UPDATE shot_generation_tasks SET status='confirmed', retry_count=retry_count+1,"
        " confirmed_at=strftime('%%s','now'), confirmed_by=?, fail_reason=NULL,"
        " updated_at=strftime('%%s','now') WHERE task_id=?", (user or "local", task_id)
    )
    return get_task(conn, task_id)


def stats(conn, project_id: str) -> dict:
    rows = conn.execute(
        "SELECT status, COUNT(*) c, SUM(cost_spent) s FROM shot_generation_tasks"
        " WHERE project_id=? GROUP BY status", (project_id,)
    ).fetchall()
    by_status = {r["status"]: {"count": r["c"], "cost": round(r["s"] or 0, 2)} for r in rows}
    failed_cost = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM gen_cost_records c"
        " JOIN shot_generation_tasks t ON c.task_id=t.task_id"
        " WHERE t.project_id=? AND c.is_failed=1", (project_id,)
    ).fetchone()[0]
    return {
        "by_status": by_status,
        "total": sum(v["count"] for v in by_status.values()),
        "cost_spent": round(sum(v["cost"] for v in by_status.values()), 2),
        "failed_cost": round(failed_cost or 0, 2),
        "pending_confirm": by_status.get("draft", {}).get("count", 0),
    }
