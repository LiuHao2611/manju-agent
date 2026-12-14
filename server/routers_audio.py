# -*- coding: utf-8 -*-
"""音频与译制 v2 · 路由层（SPEC-DEV-005 T1）。控制器不写业务规则，不触发模型调用。"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import audio_service as svc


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


# ---- 音色库
@api.get("/projects/{project_id}/voices")
async def list_voices(project_id: str):
    return _read(lambda c: svc.list_voices(c, project_id))


@api.post("/projects/{project_id}/voices")
async def create_voice(project_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_voice(c, project_id, body))


# ---- 配音表
@api.get("/projects/{project_id}/dubs")
async def list_dubs(project_id: str, scene_id: str = None, status: str = None):
    return _read(lambda c: svc.list_dubs(c, project_id, scene_id, status))


@api.post("/projects/{project_id}/dubs/sync")
async def sync_dubs(project_id: str, request: Request):
    """手动同步配音表，由用户点击触发；绝不监听台词修改自动跑。"""
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.sync_dubs(c, project_id, body.get("scene_id")))


@api.get("/projects/{project_id}/dub-stats")
async def dub_stats(project_id: str):
    return _read(lambda c: svc.stats(c, project_id))


@api.get("/projects/{project_id}/dub-alignment")
async def dub_alignment(project_id: str, scene_id: str = None):
    return _read(lambda c: svc.check_alignment(c, project_id, scene_id))


@api.patch("/dubs/{dub_id}")
async def patch_dub(dub_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_dub(c, dub_id, body))


@api.post("/dubs/{dub_id}/voiced")
async def mark_voiced(dub_id: str):
    return _write(lambda c: svc.mark_voiced(c, dub_id))


@api.post("/dubs/{dub_id}/confirm")
async def confirm_dub(dub_id: str):
    return _write(lambda c: svc.confirm_dub(c, dub_id))


@api.post("/dubs/{dub_id}/revoice")
async def revoice(dub_id: str):
    return _write(lambda c: svc.revoice(c, dub_id))


# ---- 音轨
@api.post("/dubs/{dub_id}/tracks")
async def add_track(dub_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.add_track(c, dub_id, body))


@api.post("/tracks/{track_id}/adopt")
async def adopt_track(track_id: str):
    return _write(lambda c: svc.adopt_track(c, track_id))
