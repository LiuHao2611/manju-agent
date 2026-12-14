# -*- coding: utf-8 -*-
"""资产与一致性 v2 · 路由层（SPEC-DEV-002 T1）。"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import asset_service as svc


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


@api.get("/projects/{project_id}/asset-v2")
async def list_assets(project_id: str, type: str = None):
    return _read(lambda c: svc.list_assets(c, project_id, type))


@api.post("/projects/{project_id}/asset-v2")
async def create_asset(project_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_asset(c, project_id, body))


@api.get("/asset-v2/{asset_id}")
async def get_asset(asset_id: str):
    return _read(lambda c: svc.get_asset(c, asset_id))


@api.patch("/asset-v2/{asset_id}")
async def patch_asset(asset_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_asset(c, asset_id, body))


@api.post("/asset-v2/{asset_id}/looks")
async def create_look(asset_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.create_look(c, asset_id, body))


@api.patch("/asset-v2/looks/{look_id}")
async def patch_look(look_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_look(c, look_id, body))


@api.post("/asset-v2/looks/{look_id}/refs")
async def add_ref(look_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.add_ref(
        c, look_id,
        kind=body.get("kind", ""),
        file_path=body.get("file_path", ""),
        locked=body.get("locked", 0),
    ))


# ---------------------------------------------------------------- B2/B3/B4 设定项
# 三类结构相同，用一组通用端点 + kind 参数；kind 白名单在 svc._SUB_ENTITIES。

@api.get("/asset-v2/{asset_id}/sub/{kind}")
async def list_sub_items(asset_id: str, kind: str):
    return _read(lambda c: svc.list_sub(c, asset_id, kind))


@api.post("/asset-v2/{asset_id}/sub/{kind}")
async def add_sub_item(asset_id: str, kind: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.add_sub(c, asset_id, kind, body))


@api.patch("/asset-v2/sub/{item_id}/{kind}")
async def patch_sub_item(item_id: str, kind: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_sub(c, item_id, kind, body))


@api.delete("/asset-v2/sub/{item_id}/{kind}")
async def remove_sub_item(item_id: str, kind: str):
    return _write(lambda c: svc.remove_sub(c, item_id, kind))


@api.post("/asset-v2/{asset_id}/bind-character")
async def bind_character(asset_id: str):
    """把角色资产挂到剧本角色，让分镜页能选到这个人。"""
    return _write(lambda c: svc.bind_to_script_character(c, asset_id))
