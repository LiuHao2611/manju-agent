# -*- coding: utf-8 -*-
"""分镜与导演控制 v2 · 路由层（SPEC-DEV-003 T1）。

分层与事务纪律同 routers_script：本文件只做解析 / 调用 / 格式化，业务规则在
storyboard_service；db.get_conn() 不自动提交，写端点必须走 _write。
"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import storyboard_service as sb


def _json_field(body: dict, key: str, default=None):
    return body.get(key, default)


def _read(fn):
    conn = get_conn()
    try:
        return ok(fn(conn))
    finally:
        conn.close()


def _write(fn):
    conn = get_conn()
    try:
        res = fn(conn)
        conn.commit()
        return ok(res)
    finally:
        conn.close()


# ---------------------------------------------------------------- 镜

@api.get("/script/scenes/{scene_id}/shots")
async def script_list_shots(scene_id: str):
    return _read(lambda c: sb.list_shots(c, scene_id))


@api.get("/script/scenes/{scene_id}/shots/stats")
async def script_scene_stats(scene_id: str):
    return _read(lambda c: sb.scene_stats(c, scene_id))


@api.post("/script/scenes/{scene_id}/shots")
async def script_create_shot(scene_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: sb.create_shot(c, scene_id, body))


@api.post("/script/scenes/{scene_id}/shots/batch")
async def script_batch_shots(scene_id: str, request: Request):
    """宫格批产：一次建 N 镜（仍可逐镜改，不是不可拆的批次）。"""
    body = await request.json()
    return _write(lambda c: sb.batch_create(
        c, scene_id,
        count=_json_field(body, "count", 1),
        template=_json_field(body, "template", {}) or {},
    ))


@api.post("/script/scenes/{scene_id}/shots/reorder")
async def script_reorder_shots(scene_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: sb.reorder_shots(c, scene_id, _json_field(body, "ordered_ids", [])))


@api.patch("/script/shots/{shot_id}")
async def script_patch_shot(shot_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: sb.patch_shot(c, shot_id, body))


@api.post("/script/shots/{shot_id}/drop")
async def script_drop_shot(shot_id: str, request: Request):
    body = await request.json() if request is not None else {}
    return _write(lambda c: sb.drop_shot(c, shot_id, _json_field(body, "reason", "")))
