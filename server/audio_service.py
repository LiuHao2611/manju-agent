# -*- coding: utf-8 -*-
"""音频与译制 v2 · 服务层（SPEC-DEV-005 T1）。

硬规则（05 §7 + 用户长期红线）：
  · 台词修改**绝不**触发自动重配或重新生成画面。本层只提供「同步」端点，
    由用户手动调用，且同步只补新行/更新时长快照，不碰已配/已确认条目。
  · 一句台词在同一语种只有一条采用音轨（adopted=1 唯一）。
  · 字幕/台词时长不得超出所属镜头范围；超出时给出可读提示，不擅自改镜头。
  · 外部音色必须有 source + license。
"""
import secrets
import time

from common import ApiError

_DUB_FIELDS = ("voice_id", "emotion", "speed", "pause_ms", "status", "note")
_TRACK_FIELDS = ("kind", "file_path", "duration_ms", "source", "license")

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


# ---------------------------------------------------------------- 音色库

def list_voices(conn, project_id: str) -> list:
    rows = conn.execute(
        "SELECT * FROM audio_voices WHERE project_id=? AND status<>'disabled' ORDER BY name",
        (project_id,),
    ).fetchall()
    return [_row(r) for r in rows]


def create_voice(conn, project_id: str, fields: dict) -> dict:
    name = (fields.get("name") or "").strip()
    if not name:
        raise ApiError("MISSING_FIELD", "音色要起名")
    kind = fields.get("kind", "preset")
    if kind not in ("preset", "clone", "upload"):
        raise ApiError("INVALID_PARAMS", "非法音色类型: %s" % kind)
    if kind in ("clone", "upload"):
        if not (fields.get("source") or "").strip():
            raise ApiError("MISSING_FIELD", "外部音色必须写来源")
        if not (fields.get("license") or "").strip():
            raise ApiError("MISSING_FIELD", "外部音色必须有授权记录")

    cols = ["voice_id", "project_id", "name", "kind"] + [
        k for k in ("language", "gender", "age_range", "tags", "sample_path",
                    "source", "license", "status", "bound_asset_id") if k in fields
    ]
    args = [_uid("vo"), project_id, name, kind] + [fields[k] for k in cols[4:]]
    conn.execute(
        "INSERT INTO audio_voices (%s) VALUES (%s)" % (", ".join(cols), ",".join("?" * len(cols))),
        args,
    )
    return _row(conn.execute("SELECT * FROM audio_voices WHERE voice_id=?", (args[0],)).fetchone())


# ---------------------------------------------------------------- 配音表

def list_dubs(conn, project_id: str, scene_id: str = None, status: str = None) -> list:
    """配音表，带台词正文、角色名、采用音轨。"""
    sql = ("SELECT d.*, l.text AS line_text, l.kind AS line_kind, l.character_id AS src_character_id,"
           " ch.name AS character_name, v.name AS voice_name"
           " FROM dub_lines d"
           " JOIN script_lines l ON d.line_id=l.line_id"
           " LEFT JOIN script_characters ch ON d.character_id=ch.character_id"
           " LEFT JOIN audio_voices v ON d.voice_id=v.voice_id"
           " WHERE d.project_id=?")
    args = [project_id]
    if scene_id:
        sql += " AND d.scene_id=?"
        args.append(scene_id)
    if status:
        sql += " AND d.status=?"
        args.append(status)
    sql += ' AND l.status<>\'dropped\' ORDER BY d.scene_id, l."index"'
    rows = conn.execute(sql, args).fetchall()

    out = []
    if not rows:
        return out

    # 一次查出全部音轨再按 dub_id 分组，避免逐行 N+1
    dub_ids = [r["dub_id"] for r in rows]
    ph = ",".join("?" * len(dub_ids))
    track_rows = conn.execute(
        "SELECT * FROM audio_tracks WHERE dub_id IN (%s) ORDER BY version" % ph, dub_ids
    ).fetchall()
    by_dub = {}
    for tr in track_rows:
        by_dub.setdefault(tr["dub_id"], []).append(_row(tr))

    for r in rows:
        d = _row(r)
        tracks = by_dub.get(d["dub_id"], [])
        d["tracks"] = tracks
        d["adopted_track"] = next((t for t in tracks if t["adopted"]), None)
        out.append(d)
    return out


def sync_dubs(conn, project_id: str, scene_id: str = None) -> dict:
    """手动同步配音表：补新台词行、刷新时长快照。**不动**已配/已确认条目的状态。
    
    这是唯一能改 dub_lines 的批量入口，且必须由用户点击触发——
    不监听台词修改，不自动重配。
    """
    sql = ("SELECT l.*, s.scene_id FROM script_lines l"
           " JOIN script_scenes s ON l.scene_id=s.scene_id"
           " JOIN script_episodes e ON s.episode_id=e.episode_id"
           " JOIN script_seasons se ON e.season_id=se.season_id"
           " WHERE se.project_id=? AND l.status<>'dropped'")
    args = [project_id]
    if scene_id:
        sql += " AND l.scene_id=?"
        args.append(scene_id)
    lines = conn.execute(sql, args).fetchall()

    added = 0
    refreshed = 0
    for ln in lines:
        existing = conn.execute("SELECT * FROM dub_lines WHERE line_id=?", (ln["line_id"],)).fetchone()
        secs = ln["est_secs"]
        if existing is None:
            conn.execute(
                "INSERT INTO dub_lines (dub_id, project_id, line_id, scene_id, character_id, est_secs, status)"
                " VALUES (?,?,?,?,?,?, 'unvoiced')",
                (_uid("dub"), project_id, ln["line_id"], ln["scene_id"],
                 ln["character_id"], secs),
            )
            added += 1
        elif existing["status"] in ("unvoiced", "needs_revoice"):
            # 已配/已确认的不动——台词改了也不擅自重配
            conn.execute("UPDATE dub_lines SET est_secs=?, updated_at=strftime('%%s','now')"
                         " WHERE dub_id=?", (secs, existing["dub_id"]))
            refreshed += 1

    return {"added": added, "refreshed": refreshed,
            "total": len(list_dubs(conn, project_id, scene_id))}


def patch_dub(conn, dub_id: str, fields: dict) -> dict:
    d = conn.execute("SELECT * FROM dub_lines WHERE dub_id=?", (dub_id,)).fetchone()
    if d is None:
        raise ApiError("DUB_NOT_FOUND")
    if d["status"] == "confirmed":
        raise ApiError("INVALID_STATE", "已确认的配音条目不能改，先退回需重配")

    vals = {k: fields[k] for k in _DUB_FIELDS if k in fields}
    if "voice_id" in vals and vals["voice_id"]:
        v = conn.execute(
            "SELECT status FROM audio_voices WHERE voice_id=?", (vals["voice_id"],)
        ).fetchone()
        if v is None or v["status"] == "disabled":
            raise ApiError("INVALID_PARAMS", "这个音色不可用")
        if v["status"] == "pending_license":
            raise ApiError("INVALID_PARAMS", "这个音色还没授权，不能用于生成")
    if "speed" in vals:
        vals["speed"] = float(vals["speed"])
        if vals["speed"] <= 0 or vals["speed"] > 3:
            raise ApiError("INVALID_PARAMS", "语速要在 0..3 之间")
    if vals:
        sets = ", ".join("%s=?" % k for k in vals)
        conn.execute(
            "UPDATE dub_lines SET %s, updated_at=strftime('%%s','now') WHERE dub_id=?"
            % sets, list(vals.values()) + [dub_id]
        )
    return _dub_detail(conn, dub_id)


def mark_voiced(conn, dub_id: str) -> dict:
    d = conn.execute("SELECT * FROM dub_lines WHERE dub_id=?", (dub_id,)).fetchone()
    if d is None:
        raise ApiError("DUB_NOT_FOUND")
    if d["status"] not in ("unvoiced", "needs_revoice"):
        raise ApiError("INVALID_STATE", "当前状态不能标为已配")
    conn.execute(
        "UPDATE dub_lines SET status='voiced', updated_at=strftime('%%s','now') WHERE dub_id=?",
        (dub_id,)
    )
    return _dub_detail(conn, dub_id)


def confirm_dub(conn, dub_id: str) -> dict:
    """已确认才进入口型与合成。必须有采用音轨才能确认。"""
    d = conn.execute("SELECT * FROM dub_lines WHERE dub_id=?", (dub_id,)).fetchone()
    if d is None:
        raise ApiError("DUB_NOT_FOUND")
    tr = conn.execute("SELECT 1 FROM audio_tracks WHERE dub_id=? AND adopted=1", (dub_id,)).fetchone()
    if tr is None:
        raise ApiError("NO_ADOPTED_TRACK")
    if d["status"] != "voiced":
        raise ApiError("INVALID_STATE", "只有已配的条目能确认")
    conn.execute(
        "UPDATE dub_lines SET status='confirmed', updated_at=strftime('%%s','now') WHERE dub_id=?",
        (dub_id,)
    )
    return _dub_detail(conn, dub_id)


def revoice(conn, dub_id: str) -> dict:
    """需要重配：退回 needs_revoice，不删除已有音轨。"""
    conn.execute(
        "UPDATE dub_lines SET status='needs_revoice', updated_at=strftime('%%s','now') WHERE dub_id=?",
        (dub_id,)
    )
    return _dub_detail(conn, dub_id)


# ---------------------------------------------------------------- 音轨

def add_track(conn, dub_id: str, fields: dict) -> dict:
    d = conn.execute("SELECT * FROM dub_lines WHERE dub_id=?", (dub_id,)).fetchone()
    if d is None:
        raise ApiError("DUB_NOT_FOUND")
    vals = {k: fields[k] for k in _TRACK_FIELDS if k in fields}
    kind = vals.get("kind", "dialogue")
    if kind not in ("dialogue", "narration", "music", "sfx", "ambient"):
        raise ApiError("INVALID_PARAMS", "非法音轨类型: %s" % kind)
    if kind in ("music", "sfx") and not (vals.get("license") or "").strip():
        raise ApiError("MISSING_FIELD", "音乐和音效必须写授权来源")

    ver = conn.execute(
        "SELECT COALESCE(MAX(version),0)+1 FROM audio_tracks WHERE dub_id=?", (dub_id,)
    ).fetchone()[0]
    cols = ["track_id", "dub_id", "project_id", "version", "kind"] + [
        k for k in _TRACK_FIELDS if k in vals and k != "kind"
    ]
    args = [_uid("tr"), dub_id, d["project_id"], ver, kind] + [vals[k] for k in cols[5:]]
    conn.execute(
        "INSERT INTO audio_tracks (%s) VALUES (%s)" % (", ".join(cols), ",".join("?" * len(cols))),
        args,
    )

    # 第一条音轨自动采用；后续为候选，须显式 adopt
    if ver == 1:
        conn.execute("UPDATE audio_tracks SET adopted=1, status='adopted' WHERE track_id=?", (args[0],))
    return _dub_detail(conn, dub_id)


def adopt_track(conn, track_id: str) -> dict:
    tr = conn.execute("SELECT * FROM audio_tracks WHERE track_id=?", (track_id,)).fetchone()
    if tr is None:
        raise ApiError("TRACK_NOT_FOUND")
    # 唯一采用：同 dub 下其他全部取消
    conn.execute("UPDATE audio_tracks SET adopted=0, status='candidate' WHERE dub_id=?", (tr["dub_id"],))
    conn.execute(
        "UPDATE audio_tracks SET adopted=1, status='adopted' WHERE track_id=?", (track_id,)
    )
    return _dub_detail(conn, tr["dub_id"])


# ---------------------------------------------------------------- 校验与读

def check_alignment(conn, project_id: str, scene_id: str = None) -> list:
    """台词时长 vs 所属镜头时长。超出给处理建议，不擅改镜头。"""
    sql = ("SELECT d.dub_id, d.est_secs, sh.duration_ms, sh.\"index\" AS shot_index,"
           " l.text FROM dub_lines d"
           " JOIN script_lines l ON d.line_id=l.line_id"
           " LEFT JOIN script_shots sh ON sh.line_id=l.line_id"
           " WHERE d.project_id=? AND d.est_secs IS NOT NULL")
    args = [project_id]
    if scene_id:
        sql += " AND d.scene_id=?"
        args.append(scene_id)
    out = []
    for r in conn.execute(sql, args).fetchall():
        if r["duration_ms"] is None:
            continue
        over = (r["est_secs"] * 1000) > r["duration_ms"]
        if over:
            out.append({
                "dub_id": r["dub_id"],
                "line_preview": (r["text"] or "")[:24],
                "line_secs": round(r["est_secs"], 1),
                "shot_secs": round(r["duration_ms"] / 1000, 1),
                "shot_index": r["shot_index"],
                "suggestions": ["压缩语速", "回分镜延长镜头", "拆分台词"],
            })
    return out


def stats(conn, project_id: str) -> dict:
    rows = conn.execute(
        "SELECT status, COUNT(*) c FROM dub_lines WHERE project_id=? GROUP BY status", (project_id,)
    ).fetchall()
    by = {r["status"]: r["c"] for r in rows}
    return {
        "by_status": by,
        "total": sum(by.values()),
        "adopted_tracks": conn.execute(
            "SELECT COUNT(*) FROM audio_tracks WHERE project_id=? AND adopted=1", (project_id,)
        ).fetchone()[0],
    }


def _dub_detail(conn, dub_id: str) -> dict:
    d = conn.execute(
        "SELECT d.*, l.text AS line_text, ch.name AS character_name, v.name AS voice_name"
        " FROM dub_lines d"
        " JOIN script_lines l ON d.line_id=l.line_id"
        " LEFT JOIN script_characters ch ON d.character_id=ch.character_id"
        " LEFT JOIN audio_voices v ON d.voice_id=v.voice_id"
        " WHERE d.dub_id=?", (dub_id,)
    ).fetchone()
    if d is None:
        raise ApiError("DUB_NOT_FOUND")
    out = _row(d)
    out["tracks"] = [_row(x) for x in conn.execute(
        "SELECT * FROM audio_tracks WHERE dub_id=? ORDER BY version", (dub_id,)
    ).fetchall()]
    out["adopted_track"] = next((t for t in out["tracks"] if t["adopted"]), None)
    return out
