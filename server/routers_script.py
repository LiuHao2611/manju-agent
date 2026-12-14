# -*- coding: utf-8 -*-
"""剧本与内容策划模块 v2 · 路由层（SPEC-DEV-001 T4）。

结构 CRUD 端点（AI/版本/导入导出等见后续 T8–T12 任务）。分层约束：本文件只做
解析 / 守卫 / 调用 script_service / 格式化；业务规则一律在服务层。

注册方式：routers.py 门面以 import 副作用注册（与 routers_projects 一致，
禁止 include_router）。端点统一 @api.get/@api.post（红线：不用 @app.*）。

事务纪律（2026-12-03 冒烟实证）：db.get_conn() **不自动提交**，写端点必须
conn.commit()。漏提交时同连接内读得到、下一请求全部消失，pytest（单连接）
无法发现——只能靠 HTTP 冒烟捕获。故读写统一走 _read/_write。
"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import script_service as svc


def _json_field(body: dict, key: str, default=None):
    v = body.get(key, default)
    return v


def _read(fn):
    """只读端点：不提交事务。"""
    conn = get_conn()
    try:
        return ok(fn(conn))
    finally:
        conn.close()


def _write(fn):
    """写端点：成功才提交，抛错即回滚（finally 只负责关闭）。"""
    conn = get_conn()
    try:
        res = fn(conn)
        conn.commit()
        return ok(res)
    finally:
        conn.close()


# ---------------------------------------------------------------- 剧本树 / 角色

@api.get("/projects/{project_id}/script/tree")
async def script_get_tree(project_id: str):
    return _write(lambda c: svc.get_tree(c, project_id))  # 首次进入会自建季/集，需提交


@api.get("/projects/{project_id}/script/characters")
async def script_list_characters(project_id: str):
    return _read(lambda c: svc.list_characters(c, project_id))


@api.patch("/script/characters/{character_id}")
async def script_patch_character(character_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_character(c, body.get("project_id"), character_id, body))


# ---------------------------------------------------------------- 集

@api.post("/projects/{project_id}/script/episodes")
async def script_create_episodes(project_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_episodes(
        c, project_id, _json_field(body, "season_id"),
        count=_json_field(body, "count", 1),
        index=_json_field(body, "index"),
    ))


@api.get("/script/episodes/{episode_id}")
async def script_get_episode(episode_id: str):
    return _read(lambda c: svc.get_episode_detail(c, episode_id))


@api.patch("/script/episodes/{episode_id}")
async def script_patch_episode(episode_id: str, request: Request):
    body = await request.json()
    fields = {k: v for k, v in body.items() if k != "project_id"}
    return _write(lambda c: svc.patch_episode(c, episode_id, fields, body.get("project_id")))


@api.post("/script/episodes/{episode_id}/drop")
async def script_drop_episode(episode_id: str, request: Request):
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.drop_episode(c, episode_id, _json_field(body, "reason", "")))


@api.post("/script/seasons/{season_id}/reorder-episodes")
async def script_reorder_episodes(season_id: str, request: Request):
    """按给定顺序重排该季集序；锁定集位置不可变（守卫在服务层）。"""
    body = await request.json()
    ordered = _json_field(body, "ordered_ids")
    project_id = _json_field(body, "project_id")
    return _write(lambda c: svc.reorder_episodes(c, project_id, season_id, ordered or []))


# ---------------------------------------------------------------- 场

@api.post("/script/episodes/{episode_id}/scenes")
async def script_create_scene(episode_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_scene(c, episode_id, body))


@api.patch("/script/scenes/{scene_id}")
async def script_patch_scene(scene_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_scene(c, scene_id, body))


@api.post("/script/scenes/{scene_id}/drop")
async def script_drop_scene(scene_id: str, request: Request):
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.drop_scene(c, scene_id, _json_field(body, "reason", "")))


# ---------------------------------------------------------------- 台词

@api.get("/script/scenes/{scene_id}/lines")
async def script_list_lines(scene_id: str):
    return _read(lambda c: svc.list_lines(c, scene_id))


@api.post("/script/scenes/{scene_id}/lines")
async def script_create_line(scene_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_line(c, scene_id, body))


@api.patch("/script/lines/{line_id}")
async def script_patch_line(line_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_line(c, line_id, body))


@api.post("/script/lines/{line_id}/drop")
async def script_drop_line(line_id: str, request: Request):
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.drop_line(c, line_id, _json_field(body, "reason", "")))


# ---------------------------------------------------------------- 人物小传（A2 / T8）
@api.get("/projects/{project_id}/script/bios")
async def script_bios(project_id: str):
    return _read(lambda c: svc.list_bios(c, project_id))


@api.patch("/script/bios/{character_id}")
async def script_bio_patch(character_id: str, request: Request):
    b = await request.json()
    pid = b.pop("project_id", "")
    if not pid:
        raise ApiError("MISSING_FIELD", "project_id 必填")
    return _write(lambda c: svc.upsert_bio(c, pid, character_id, b))


# ---------------------------------------------------------------- 人物关系图谱（A3 / T9）
@api.get("/projects/{project_id}/script/relations")
async def script_relations(project_id: str):
    return _read(lambda c: svc.list_relations(c, project_id))


@api.post("/projects/{project_id}/script/relations")
async def script_relation_create(project_id: str, request: Request):
    b = await request.json()
    return _write(lambda c: svc.create_relation(c, project_id, b))


@api.patch("/projects/{project_id}/script/relations/{rid}")
async def script_relation_patch(project_id: str, rid: str, request: Request):
    b = await request.json()
    return _write(lambda c: svc.patch_relation(c, project_id, rid, b))


@api.get("/projects/{project_id}/script/characters/{cid}/scenes")
async def script_character_scenes(project_id: str, cid: str):
    return _read(lambda c: svc.character_scenes(c, project_id, cid))


@api.post("/projects/{project_id}/script/characters")
async def script_character_create(project_id: str, request: Request):
    b = await request.json()
    return _write(lambda c: svc.create_character(c, project_id, b))


# ---------------------------------------------------------------- 章节事件表（A5/A6 / T9）
@api.get("/projects/{project_id}/script/events")
async def script_events(project_id: str):
    return _read(lambda c: svc.list_events(c, project_id))


@api.post("/projects/{project_id}/script/events")
async def script_event_create(project_id: str, request: Request):
    b = await request.json()
    return _write(lambda c: svc.create_event(c, project_id, b))


@api.patch("/projects/{project_id}/script/events/{eid}")
async def script_event_patch(project_id: str, eid: str, request: Request):
    b = await request.json()
    return _write(lambda c: svc.patch_event(c, project_id, eid, b))
