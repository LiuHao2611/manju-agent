# -*- coding: utf-8 -*-
"""剧本与内容策划模块 v2 · 服务层（SPEC-DEV-001 T3）。

职责：集→场→台词三级结构的 CRUD 与业务规则（锁定/废弃/调序/改名联动/legacy 守卫）。
分层约束：本文件不 import 任何 HTTP 类型；所有函数接收 conn（路由层传 db.get_conn()，
测试传内存库连接），业务错误统一抛 common.ApiError（name 已在 ERROR_CODES 登记）。

推翻重做（用户决策 1，2026-12-03）：本服务只读写 script_* 新表；
旧 segments/shots 链路零接触，v2/legacy 唯一判定真源 = projects.content_structure。
"""
import json
import time
import secrets

from common import ApiError

# ---------------------------------------------------------------- 基础工具

_EPISODE_FIELDS = ("title", "one_line", "goal", "hook_open", "hook_mid", "hook_end", "status")
_SCENE_FIELDS = ("index", "int_ext", "location", "time_weather", "action", "beat", "status", "asset_id")
_LINE_FIELDS = ("character_id", "kind", "text", "voice_id", "emotion", "status")
_CHARACTER_FIELDS = ("name", "summary", "asset_id")
_INT_EXT_SET = ("INT", "EXT", "INT/EXT")
_LINE_KIND_SET = ("dialogue", "narration", "voiceover", "inner")
_EP_STATUS_SET = ("draft", "confirmed", "locked", "delivered", "dropped")
_SC_STATUS_SET = ("draft", "edited", "confirmed", "dropped")
_CN_READ_SPEED = 4.5  # 字/秒，est_secs 估算用


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int) -> str:
    """十进制 → 36 进制（不能用 format(n,'36')：那是「宽度 36 右对齐的十进制」）。"""
    out = []
    while n:
        n, r = divmod(n, 36)
        out.append(_B36[r])
    return "".join(reversed(out)) or "0"


def _uid(prefix: str) -> str:
    return "%s_%s%s" % (prefix, _b36(int(time.time() * 1000)), secrets.token_hex(2))


def _row(r) -> dict:
    return dict(r) if r is not None else None


def _est_secs(text: str):
    """按中文读速估算台词时长（秒）；纯标点/空白返回 None。"""
    if not text:
        return None
    n = len([c for c in text if not c.isspace()])
    return round(n / _CN_READ_SPEED, 1) if n else None


def _touch(conn, table: str, key_col: str, key: str):
    conn.execute(
        "UPDATE %s SET updated_at=strftime('%%s','now') WHERE %s=?" % (table, key_col),
        (key,),
    )


# ---------------------------------------------------------------- 守卫与初始化

def guard_v2(conn, project_id: str) -> dict:
    """v2 写入守卫：项目存在且 content_structure='v2'，否则抛错。"""
    r = conn.execute(
        "SELECT project_id, content_structure FROM projects WHERE project_id=?",
        (project_id,),
    ).fetchone()
    if r is None:
        raise ApiError("NOT_FOUND", "项目不存在: %s" % project_id)
    if (r["content_structure"] or "legacy") != "v2":
        raise ApiError("SCRIPT_STRUCTURE_ONLY_V2")
    return _row(r)


def mark_v2(conn, project_id: str):
    """新项目首次进入剧本工作台：置 'v2'（幂等）。"""
    conn.execute(
        "UPDATE projects SET content_structure='v2' WHERE project_id=? AND content_structure<>'v2'",
        (project_id,),
    )


def ensure_first_season(conn, project_id: str) -> str:
    """首次调用 tree 时：建第 1 季第 1 集并标记 v2。返回 season_id。"""
    r = conn.execute(
        "SELECT season_id FROM script_seasons WHERE project_id=? ORDER BY \"index\" LIMIT 1",
        (project_id,),
    ).fetchone()
    if r is not None:
        return r["season_id"]
    season_id = _uid("ssn")
    conn.execute(
        'INSERT INTO script_seasons (season_id, project_id, "index", title) VALUES (?,?,1,?)',
        (season_id, project_id, "第一季"),
    )
    episode_id = _uid("ep")
    conn.execute(
        'INSERT INTO script_episodes (episode_id, season_id, "index", title) VALUES (?,?,1,?)',
        (episode_id, season_id, "第 1 集"),
    )
    mark_v2(conn, project_id)
    return season_id


# ---------------------------------------------------------------- 树与详情

def get_tree(conn, project_id: str) -> list:
    """季→集（含场数/台词数/状态）三级树。legacy 项目直接拒绝（前端不渲染入口）。"""
    guard_v2(conn, project_id)
    ensure_first_season(conn, project_id)
    seasons = conn.execute(
        'SELECT * FROM script_seasons WHERE project_id=? ORDER BY "index"',
        (project_id,),
    ).fetchall()
    out = []
    for s in seasons:
        eps = conn.execute(
            'SELECT e.* ,'
            ' (SELECT COUNT(*) FROM script_scenes c WHERE c.episode_id=e.episode_id AND c.status<>\'dropped\') AS scene_count,'
            ' (SELECT COUNT(*) FROM script_lines l JOIN script_scenes c ON l.scene_id=c.scene_id'
            '   WHERE c.episode_id=e.episode_id AND l.status<>\'dropped\') AS line_count'
            ' FROM script_episodes e WHERE e.season_id=? ORDER BY e."index"',
            (s["season_id"],),
        ).fetchall()
        out.append({
            **_row(s),
            "episodes": [_row(e) for e in eps],
        })
    return out


def get_episode_detail(conn, episode_id: str) -> dict:
    """集详情：场列表（含每场台词数与首末台词预览）。"""
    ep = conn.execute(
        "SELECT * FROM script_episodes WHERE episode_id=?", (episode_id,)
    ).fetchone()
    if ep is None or ep["status"] == "dropped":
        raise ApiError("SCRIPT_EPISODE_NOT_FOUND")
    scenes = conn.execute(
        'SELECT c.*,'
        ' (SELECT COUNT(*) FROM script_lines l WHERE l.scene_id=c.scene_id AND l.status<>\'dropped\') AS line_count'
        ' FROM script_scenes c WHERE c.episode_id=? ORDER BY c."index"',
        (episode_id,),
    ).fetchall()
    return {**_row(ep), "scenes": [_row(c) for c in scenes]}


def list_characters(conn, project_id: str) -> list:
    """剧本角色 + 小传状态 + 出场统计（场数/台词数）。"""
    rows = conn.execute(
        "SELECT ch.*, b.status AS bio_status FROM script_characters ch"
        " LEFT JOIN script_bios b ON b.character_id=ch.character_id"
        " WHERE ch.project_id=? AND ch.status<>'dropped' ORDER BY ch.created_at",
        (project_id,),
    ).fetchall()
    out = []
    for r in rows:
        cid = r["character_id"]
        scenes = conn.execute(
            "SELECT COUNT(DISTINCT l.scene_id) FROM script_lines l"
            " JOIN script_scenes c ON l.scene_id=c.scene_id"
            " JOIN script_episodes e ON c.episode_id=e.episode_id"
            " JOIN script_seasons s ON e.season_id=s.season_id"
            " WHERE l.character_id=? AND l.status<>'dropped' AND s.project_id=?",
            (cid, project_id),
        ).fetchone()[0]
        lines = conn.execute(
            "SELECT COUNT(*) FROM script_lines l WHERE l.character_id=? AND l.status<>'dropped'",
            (cid,),
        ).fetchone()[0]
        out.append({**_row(r), "scene_count": scenes, "line_count": lines})
    return out


# ---------------------------------------------------------------- 集

def create_episodes(conn, project_id: str, season_id: str, count: int = 1, index: int = None) -> list:
    guard_v2(conn, project_id)
    if not season_id:
        raise ApiError("MISSING_FIELD", "season_id 必填")
    owned = conn.execute(
        "SELECT 1 FROM script_seasons WHERE season_id=? AND project_id=?",
        (season_id, project_id),
    ).fetchone()
    if owned is None:
        raise ApiError("INVALID_PARAMS", "季不存在或不属于该项目")
    r = conn.execute(
        "SELECT MAX(\"index\") FROM script_episodes WHERE season_id=?", (season_id,)
    ).fetchone()
    nxt = ((r[0] or 0) + 1) if index is None else index
    created = []
    for i in range(max(1, min(int(count), 50))):
        eid = _uid("ep")
        conn.execute(
            'INSERT INTO script_episodes (episode_id, season_id, "index", title) VALUES (?,?,?,?)',
            (eid, season_id, nxt + i, "第 %d 集" % (nxt + i)),
        )
        created.append({"episode_id": eid, "index": nxt + i})
    return created


def _load_episode(conn, episode_id: str, include_dropped=False) -> dict:
    r = conn.execute(
        "SELECT * FROM script_episodes WHERE episode_id=?", (episode_id,)
    ).fetchone()
    if r is None or (r["status"] == "dropped" and not include_dropped):
        raise ApiError("SCRIPT_EPISODE_NOT_FOUND")
    return _row(r)


def patch_episode(conn, episode_id: str, fields: dict, project_id: str = None) -> dict:
    """锁定守卫：locked=1 时除显式 unlock 外一律拒绝。"""
    ep = _load_episode(conn, episode_id)
    if project_id:
        guard_v2(conn, project_id)
    if ep["locked"]:
        unlock = set(fields) == {"locked"} and fields["locked"] in (0, False)
        if not unlock:
            raise ApiError("SCRIPT_LOCKED", "集已锁定，仅允许解锁操作")
    sets, vals = [], []
    for k in _EPISODE_FIELDS:
        if k in fields:
            if k == "status" and fields[k] not in _EP_STATUS_SET:
                raise ApiError("INVALID_PARAMS", "非法集状态: %s" % fields[k])
            sets.append("%s=?" % k)
            vals.append(fields[k])
    if "locked" in fields:
        sets.append("locked=?")
        vals.append(1 if fields["locked"] else 0)
    if not sets:
        raise ApiError("MISSING_FIELD", "无可更新字段")
    vals.append(episode_id)
    conn.execute(
        "UPDATE script_episodes SET %s, updated_at=strftime('%%s','now') WHERE episode_id=?" % ",".join(sets),
        vals,
    )
    return _load_episode(conn, episode_id, include_dropped=True)


def drop_episode(conn, episode_id: str, reason: str = "") -> dict:
    _load_episode(conn, episode_id)
    conn.execute(
        "UPDATE script_episodes SET status='dropped', updated_at=strftime('%%s','now') WHERE episode_id=?",
        (episode_id,),
    )
    return _load_episode(conn, episode_id, include_dropped=True)


def reorder_episodes(conn, project_id: str, season_id: str, ordered_ids: list) -> dict:
    """按给定顺序重排；锁定集位置变化 → SCRIPT_REORDER_LOCKED。"""
    guard_v2(conn, project_id)
    owned = conn.execute(
        "SELECT 1 FROM script_seasons WHERE season_id=? AND project_id=?",
        (season_id, project_id),
    ).fetchone()
    if owned is None:
        raise ApiError("INVALID_PARAMS", "季不存在或不属于该项目")
    rows = conn.execute(
        'SELECT episode_id, "index", locked FROM script_episodes WHERE season_id=? AND status<>\'dropped\'',
        (season_id,),
    ).fetchall()
    current = {r["episode_id"]: r["index"] for r in rows}
    locked_ids = {r["episode_id"] for r in rows if r["locked"]}
    given = [i for i in ordered_ids if i in current]
    if len(given) != len(current):
        raise ApiError("INVALID_PARAMS", "排序清单必须覆盖该季全部有效集")
    for pos, eid in enumerate(given, start=1):
        if eid in locked_ids and current[eid] != pos:
            raise ApiError("SCRIPT_REORDER_LOCKED", "锁定集（原第 %d 集）位置不可变更" % current[eid])
    for pos, eid in enumerate(given, start=1):
        conn.execute(
            'UPDATE script_episodes SET "index"=? WHERE episode_id=?', (pos, eid)
        )
    return {"season_id": season_id, "ordered": given}


# ---------------------------------------------------------------- 场

def _episode_locked(conn, episode_id: str) -> bool:
    r = conn.execute(
        "SELECT locked FROM script_episodes WHERE episode_id=?", (episode_id,)
    ).fetchone()
    return bool(r and r["locked"])


def _load_scene(conn, scene_id: str, include_dropped=False) -> dict:
    r = conn.execute("SELECT * FROM script_scenes WHERE scene_id=?", (scene_id,)).fetchone()
    if r is None or (r["status"] == "dropped" and not include_dropped):
        raise ApiError("SCRIPT_SCENE_NOT_FOUND")
    return _row(r)


def create_scene(conn, episode_id: str, fields: dict) -> dict:
    ep = _load_episode(conn, episode_id)
    if ep["locked"]:
        raise ApiError("SCRIPT_LOCKED", "所属集已锁定，禁止新增场")
    r = conn.execute(
        'SELECT MAX("index") FROM script_scenes WHERE episode_id=?', (episode_id,)
    ).fetchone()
    nxt = (r[0] or 0) + 1
    sid = _uid("sc")
    int_ext = fields.get("int_ext")
    if int_ext is not None and int_ext not in _INT_EXT_SET:
        raise ApiError("INVALID_PARAMS", "int_ext 取值须为 INT/EXT/INT/EXT")
    conn.execute(
        'INSERT INTO script_scenes (scene_id, episode_id, "index", int_ext, location, time_weather, action, beat, asset_id)'
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (sid, episode_id, nxt, int_ext, fields.get("location"), fields.get("time_weather"),
         fields.get("action"), fields.get("beat"), fields.get("asset_id")),
    )
    return _load_scene(conn, sid)


def patch_scene(conn, scene_id: str, fields: dict) -> dict:
    sc = _load_scene(conn, scene_id)
    if _episode_locked(conn, sc["episode_id"]):
        raise ApiError("SCRIPT_LOCKED", "所属集已锁定")
    if "status" in fields and fields["status"] not in _SC_STATUS_SET:
        raise ApiError("INVALID_PARAMS", "非法场状态")
    if "int_ext" in fields and fields["int_ext"] not in _INT_EXT_SET:
        raise ApiError("INVALID_PARAMS", "int_ext 取值须为 INT/EXT/INT/EXT")
    sets, vals = [], []
    for k in _SCENE_FIELDS:
        if k in fields:
            sets.append("%s=?" % k)
            vals.append(fields[k])
    if not sets:
        raise ApiError("MISSING_FIELD", "无可更新字段")
    vals.append(scene_id)
    conn.execute(
        "UPDATE script_scenes SET %s, updated_at=strftime('%%s','now') WHERE scene_id=?" % ",".join(sets),
        vals,
    )
    return _load_scene(conn, scene_id)


def drop_scene(conn, scene_id: str, reason: str = "") -> dict:
    _load_scene(conn, scene_id)
    conn.execute(
        "UPDATE script_scenes SET status='dropped', updated_at=strftime('%%s','now') WHERE scene_id=?",
        (scene_id,),
    )
    return _load_scene(conn, scene_id, include_dropped=True)


# ---------------------------------------------------------------- 台词

def _load_line(conn, line_id: str, include_dropped=False) -> dict:
    r = conn.execute("SELECT * FROM script_lines WHERE line_id=?", (line_id,)).fetchone()
    if r is None or (r["status"] == "dropped" and not include_dropped):
        raise ApiError("SCRIPT_LINE_NOT_FOUND")
    return _row(r)


def list_lines(conn, scene_id: str) -> list:
    """某场的台词列表（含角色名，按 index 升序）。

    纸面渲染需要「谁说的」这件事一次到位：前端若拿 character_id 再逐条查角色，
    一场 30 句就是 30 次请求。这里 LEFT JOIN 一次带出名字。
    """
    _load_scene(conn, scene_id)
    rows = conn.execute(
        'SELECT l.*, ch.name AS character_name'
        ' FROM script_lines l'
        ' LEFT JOIN script_characters ch ON ch.character_id = l.character_id'
        ' WHERE l.scene_id=? AND l.status<>\'dropped\' ORDER BY l."index"',
        (scene_id,),
    ).fetchall()
    return [_row(r) for r in rows]


def create_line(conn, scene_id: str, fields: dict) -> dict:
    sc = _load_scene(conn, scene_id)
    if _episode_locked(conn, sc["episode_id"]):
        raise ApiError("SCRIPT_LOCKED", "所属集已锁定")
    text = (fields.get("text") or "").strip()
    if not text:
        raise ApiError("MISSING_FIELD", "台词文本必填")
    kind = fields.get("kind", "dialogue")
    if kind not in _LINE_KIND_SET:
        raise ApiError("INVALID_PARAMS", "非法台词类型")
    character_id = fields.get("character_id")
    if character_id is not None:
        r = conn.execute(
            "SELECT character_id FROM script_characters WHERE character_id=? AND status<>'dropped'",
            (character_id,),
        ).fetchone()
        if r is None:
            raise ApiError("INVALID_PARAMS", "台词引用的角色不存在或已废弃")
    r = conn.execute(
        'SELECT MAX("index") FROM script_lines WHERE scene_id=?', (scene_id,)
    ).fetchone()
    nxt = (r[0] or 0) + 1
    lid = _uid("ln")
    conn.execute(
        'INSERT INTO script_lines (line_id, scene_id, "index", character_id, kind, text, voice_id, emotion, est_secs)'
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (lid, scene_id, nxt, character_id, kind, text,
         fields.get("voice_id"), fields.get("emotion"), _est_secs(text)),
    )
    return _load_line(conn, lid)


def patch_line(conn, line_id: str, fields: dict) -> dict:
    ln = _load_line(conn, line_id)
    sc = conn.execute(
        "SELECT episode_id FROM script_scenes WHERE scene_id=?", (ln["scene_id"],)
    ).fetchone()
    if sc and _episode_locked(conn, sc["episode_id"]):
        raise ApiError("SCRIPT_LOCKED", "所属集已锁定")
    if "kind" in fields and fields["kind"] not in _LINE_KIND_SET:
        raise ApiError("INVALID_PARAMS", "非法台词类型")
    sets, vals = [], []
    for k in _LINE_FIELDS:
        if k in fields:
            sets.append("%s=?" % k)
            vals.append(fields[k])
    if "text" in fields:
        if not (fields["text"] or "").strip():
            raise ApiError("INVALID_PARAMS", "台词文本不可为空")
        sets.append("est_secs=?")
        vals.append(_est_secs(fields["text"]))
    if not sets:
        raise ApiError("MISSING_FIELD", "无可更新字段")
    vals.append(line_id)
    conn.execute(
        "UPDATE script_lines SET %s, updated_at=strftime('%%s','now') WHERE line_id=?" % ",".join(sets),
        vals,
    )
    return _load_line(conn, line_id)


def drop_line(conn, line_id: str, reason: str = "") -> dict:
    _load_line(conn, line_id)
    conn.execute(
        "UPDATE script_lines SET status='dropped', updated_at=strftime('%%s','now') WHERE line_id=?",
        (line_id,),
    )
    return _load_line(conn, line_id, include_dropped=True)


# ---------------------------------------------------------------- 角色

def patch_character(conn, project_id: str, character_id: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    r = conn.execute(
        "SELECT * FROM script_characters WHERE character_id=?", (character_id,)
    ).fetchone()
    if r is None or r["status"] == "dropped":
        raise ApiError("NOT_FOUND", "角色不存在")
    old_name = r["name"]
    sets, vals = [], []
    for k in _CHARACTER_FIELDS:
        if k in fields:
            if k == "name" and not (fields[k] or "").strip():
                raise ApiError("INVALID_PARAMS", "角色名不可为空")
            sets.append("%s=?" % k)
            vals.append(fields[k])
    if not sets:
        raise ApiError("MISSING_FIELD", "无可更新字段")
    vals.append(character_id)
    conn.execute(
        "UPDATE script_characters SET %s, updated_at=strftime('%%s','now') WHERE character_id=?" % ",".join(sets),
        vals,
    )
    new_name = fields.get("name")
    if new_name and new_name != old_name:
        _rename_in_events(conn, project_id, old_name, new_name)
    return _row(conn.execute(
        "SELECT * FROM script_characters WHERE character_id=?", (character_id,)
    ).fetchone())


def _rename_in_events(conn, project_id: str, old_name: str, new_name: str):
    """改名联动：script_events.characters（JSON 名数组）中的旧名替换（幂等，失败不阻断改名）。"""
    try:
        rows = conn.execute(
            "SELECT event_id, characters FROM script_events WHERE project_id=?", (project_id,)
        ).fetchall()
        for r in rows:
            try:
                names = json.loads(r["characters"] or "[]")
            except Exception:
                continue
            if old_name in names:
                names = [new_name if n == old_name else n for n in names]
                conn.execute(
                    "UPDATE script_events SET characters=? WHERE event_id=?",
                    (json.dumps(names, ensure_ascii=False), r["event_id"]),
                )
    except Exception:
        pass


# ---------------------------------------------------------------- 人物小传（A2 / T8）
# 表 script_bios 已建，但此前没有 service/端点，界面只能显示角色名。
# 这里补齐读写：一条角色一行，不存在则返回空（不预建垃圾行）；
# status=locked 时禁止覆盖，符合文档「锁定即冻结 / 锁定后不被 AI 覆盖」。

_BIO_FIELDS = (
    "positioning", "life_story", "motivation", "fear",
    "arc_start", "arc_turn", "arc_end", "catchphrase", "speech_style", "status",
)
_BIO_STATUS = ("pending", "confirmed", "locked")


def list_bios(conn, project_id: str) -> list:
    guard_v2(conn, project_id)
    rows = conn.execute(
        "SELECT b.*, c.name AS character_name FROM script_bios b"
        " JOIN script_characters c ON b.character_id=c.character_id"
        " WHERE c.project_id=? AND c.status<>'dropped'"
        " ORDER BY c.name", (project_id,)
    ).fetchall()
    return [_row(r) for r in rows]


def upsert_bio(conn, project_id: str, character_id: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    ch = conn.execute(
        "SELECT * FROM script_characters WHERE character_id=? AND project_id=? AND status<>'dropped'",
        (character_id, project_id),
    ).fetchone()
    if ch is None:
        raise ApiError("SCRIPT_CHAR_NOT_FOUND", "角色不存在")
    old = conn.execute(
        "SELECT * FROM script_bios WHERE character_id=?", (character_id,)
    ).fetchone()
    status = fields.get("status") or (old["status"] if old else "pending")
    # 只改 status 视为「解锁/确认」动作，允许；
    # 但带任何内容字段的修改在 locked 态必须拒绝（文档「锁定即冻结」）。
    content_keys = [k for k in _BIO_FIELDS if k != "status" and k in fields]
    if old is not None and old["status"] == "locked" and content_keys:
        raise ApiError("SCRIPT_BIO_LOCKED", "这份小传已锁定，先解锁再改")
    if status not in _BIO_STATUS:
        raise ApiError("INVALID_PARAMS", "小传状态只能是 pending/confirmed/locked")

    vals = {k: str(fields[k]).strip() for k in _BIO_FIELDS if k in fields and k != "status"}
    if old is None:
        cols = ["character_id", "status"] + list(vals.keys())
        ph = ",".join("?" for _ in cols)
        conn.execute(
            "INSERT INTO script_bios (%s) VALUES (%s)" % (",".join(cols), ph),
            [character_id, status] + list(vals.values()),
        )
    else:
        sets = ["status=?"] + ["%s=?" % k for k in vals]
        conn.execute(
            "UPDATE script_bios SET %s, updated_at=strftime('%%s','now') WHERE character_id=?"
            % ",".join(sets),
            [status] + list(vals.values()) + [character_id],
        )
    row = conn.execute(
        "SELECT b.*, c.name AS character_name FROM script_bios b"
        " JOIN script_characters c ON b.character_id=c.character_id"
        " WHERE b.character_id=?", (character_id,)
    ).fetchone()
    return _row(row)


# ---------------------------------------------------------------- 人物关系图谱（A3 / T9）
_REL_TYPES = ("kin", "mentor", "enemy", "love", "interest", "secret")
_REL_VIS = ("open", "secret")
_REL_FIELDS = ("rel_type", "visibility", "note", "start_scene_id", "status")


def list_relations(conn, project_id: str) -> list:
    guard_v2(conn, project_id)
    rows = conn.execute(
        "SELECT r.*, a.name AS from_name, b.name AS to_name,"
        " s.location AS start_scene_location"
        " FROM script_relations r"
        " JOIN script_characters a ON r.from_char=a.character_id"
        " JOIN script_characters b ON r.to_char=b.character_id"
        " LEFT JOIN script_scenes s ON r.start_scene_id=s.scene_id"
        " WHERE r.project_id=? AND r.status<>'dropped'"
        " ORDER BY r.created_at", (project_id,)
    ).fetchall()
    return [_row(r) for r in rows]


def create_relation(conn, project_id: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    a, b = fields.get("from_char"), fields.get("to_char")
    if not a or not b or a == b:
        raise ApiError("INVALID_PARAMS", "关系两端必须是两个不同角色")
    for cid in (a, b):
        ok = conn.execute(
            "SELECT 1 FROM script_characters WHERE character_id=? AND project_id=? AND status<>'dropped'",
            (cid, project_id),
        ).fetchone()
        if ok is None:
            raise ApiError("SCRIPT_CHAR_NOT_FOUND", "角色不存在")
    rt = fields.get("rel_type", "kin")
    if rt not in _REL_TYPES:
        raise ApiError("INVALID_PARAMS", "非法关系类型")
    vis = fields.get("visibility", "open")
    if vis not in _REL_VIS:
        raise ApiError("INVALID_PARAMS", "非法公开状态")

    rid = _uid("rel")
    conn.execute(
        "INSERT INTO script_relations (relation_id,project_id,from_char,to_char,rel_type,visibility,note,start_scene_id,status)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (rid, project_id, a, b, rt, vis, (fields.get("note") or "").strip(),
         fields.get("start_scene_id") or None, "active"),
    )
    return _row(conn.execute("SELECT * FROM script_relations WHERE relation_id=?", (rid,)).fetchone())


def patch_relation(conn, project_id: str, rid: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    old = conn.execute(
        "SELECT * FROM script_relations WHERE relation_id=? AND project_id=?", (rid, project_id)
    ).fetchone()
    if old is None:
        raise ApiError("SCRIPT_REL_NOT_FOUND", "关系不存在")
    vals = {}
    for k in _REL_FIELDS:
        if k not in fields:
            continue
        v = fields[k]
        if k == "rel_type" and v not in _REL_TYPES:
            raise ApiError("INVALID_PARAMS", "非法关系类型")
        if k == "visibility" and v not in _REL_VIS:
            raise ApiError("INVALID_PARAMS", "非法公开状态")
        if k == "status" and v not in ("active", "ended", "dropped"):
            raise ApiError("INVALID_PARAMS", "非法关系状态")
        vals[k] = v
    if vals:
        sets = ",".join("%s=?" % k for k in vals)
        conn.execute("UPDATE script_relations SET %s WHERE relation_id=?" % sets,
                     list(vals.values()) + [rid])
    return _row(conn.execute("SELECT * FROM script_relations WHERE relation_id=?", (rid,)).fetchone())


def character_scenes(conn, project_id: str, character_id: str) -> list:
    """点击节点列出该角色全部相关场次（A3 要求）。从台词说话人 + 场角色关联两路取。"""
    guard_v2(conn, project_id)
    rows = conn.execute(
        "SELECT DISTINCT c.scene_id, c.\"index\", c.location, c.beat,"
        " e.episode_id, e.\"index\" AS episode_index"
        " FROM script_scenes c"
        " JOIN script_episodes e ON c.episode_id=e.episode_id"
        " JOIN script_seasons s ON e.season_id=s.season_id"
        " LEFT JOIN script_lines l ON l.scene_id=c.scene_id"
        " LEFT JOIN script_shot_characters sc ON sc.character_id=?"
        " WHERE s.project_id=? AND c.status<>'dropped'"
        " AND (l.character_id=? OR sc.character_id=?)"
        ' ORDER BY e."index", c."index"',
        (character_id, project_id, character_id, character_id),
    ).fetchall()
    return [_row(r) for r in rows]


# ---------------------------------------------------------------- 剧本角色创建（A2/A3 前置）
def create_character(conn, project_id: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    name = (fields.get("name") or "").strip()
    if not name:
        raise ApiError("MISSING_FIELD", "角色名必填")
    dup = conn.execute(
        "SELECT 1 FROM script_characters WHERE project_id=? AND name=? AND status<>'dropped'",
        (project_id, name),
    ).fetchone()
    if dup is not None:
        raise ApiError("INVALID_PARAMS", "剧本里已有同名角色")
    cid = _uid("ch")
    conn.execute(
        "INSERT INTO script_characters (character_id,project_id,name,summary) VALUES (?,?,?,?)",
        (cid, project_id, name, (fields.get("summary") or "").strip()),
    )
    return _row(conn.execute("SELECT * FROM script_characters WHERE character_id=?", (cid,)).fetchone())


# ---------------------------------------------------------------- 章节事件表（A5/A6 / T9）
import json as _json

_EVENT_FIELDS = ("chapter_no", "chapter_ref", "event_desc", "consequence", "characters",
                 "emotion", "est_secs", "adapt_status")
_ADAPT = ("unadapted", "partial", "adapted", "dropped")


def list_events(conn, project_id: str) -> list:
    guard_v2(conn, project_id)
    rows = conn.execute(
        "SELECT * FROM script_events WHERE project_id=? AND adapt_status<>'dropped'"
        " ORDER BY chapter_no, created_at", (project_id,)
    ).fetchall()
    out = []
    for r in rows:
        d = _row(r)
        try:
            d["characters"] = _json.loads(d.get("characters") or "[]")
        except (ValueError, TypeError):
            d["characters"] = []
        out.append(d)
    return out


def create_event(conn, project_id: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    desc = (fields.get("event_desc") or "").strip()
    if not desc:
        raise ApiError("MISSING_FIELD", "事件描述必填")
    chapter = int(fields.get("chapter_no") or 1)
    adapt = fields.get("adapt_status", "unadapted")
    if adapt not in _ADAPT:
        raise ApiError("INVALID_PARAMS", "非法改编状态")
    chars = fields.get("characters") or []
    if isinstance(chars, str):
        try:
            chars = _json.loads(chars)
        except ValueError:
            chars = []
    if not isinstance(chars, list):
        chars = []
    eid = _uid("evt")
    conn.execute(
        "INSERT INTO script_events (event_id,project_id,chapter_no,chapter_ref,event_desc,"
        " consequence,characters,emotion,est_secs,adapt_status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (eid, project_id, chapter, (fields.get("chapter_ref") or "").strip(), desc,
         (fields.get("consequence") or "").strip(), _json.dumps(chars, ensure_ascii=False),
         (fields.get("emotion") or "").strip(), float(fields.get("est_secs") or 0), adapt),
    )
    return list_events(conn, project_id)[-1]


def patch_event(conn, project_id: str, eid: str, fields: dict) -> dict:
    guard_v2(conn, project_id)
    old = conn.execute(
        "SELECT * FROM script_events WHERE event_id=? AND project_id=?", (eid, project_id)
    ).fetchone()
    if old is None:
        raise ApiError("SCRIPT_EVENT_NOT_FOUND", "事件不存在")
    vals = {}
    for k in _EVENT_FIELDS:
        if k not in fields:
            continue
        v = fields[k]
        if k == "adapt_status" and v not in _ADAPT:
            raise ApiError("INVALID_PARAMS", "非法改编状态")
        if k == "characters":
            if isinstance(v, str):
                try:
                    v = _json.loads(v)
                except ValueError:
                    v = []
            v = _json.dumps(v if isinstance(v, list) else [], ensure_ascii=False)
        vals[k] = v
    if vals:
        conn.execute("UPDATE script_events SET %s WHERE event_id=?"
                     % ",".join("%s=?" % k for k in vals), list(vals.values()) + [eid])
    row = conn.execute("SELECT * FROM script_events WHERE event_id=?", (eid,)).fetchone()
    d = _row(row)
    try:
        d["characters"] = _json.loads(d.get("characters") or "[]")
    except (ValueError, TypeError):
        d["characters"] = []
    return d
