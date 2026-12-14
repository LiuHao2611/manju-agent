# -*- coding: utf-8 -*-
"""场景空间布局与机位 v2 · 路由层（SPEC-DEV-002 C1/C3）。"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import scene_layout_service as svc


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


# ---- 布局整体
@api.get("/asset-v2/{asset_id}/layout")
async def get_layout(asset_id: str):
    return _read(lambda c: svc.get_layout(c, asset_id))


@api.put("/asset-v2/{asset_id}/layout")
async def save_layout(asset_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.save_layout(c, asset_id, body))


# ---- 机位
@api.post("/asset-v2/{asset_id}/layout/spots")
async def add_spot(asset_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.add_spot(c, asset_id, body))


@api.patch("/asset-v2/spots/{spot_id}")
async def patch_spot(spot_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_spot(c, spot_id, body))


@api.delete("/asset-v2/spots/{spot_id}")
async def remove_spot(spot_id: str):
    return _write(lambda c: svc.remove_spot(c, spot_id))


# ---- 标记
@api.post("/asset-v2/{asset_id}/layout/marks")
async def add_mark(asset_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.add_mark(c, asset_id, body))


@api.patch("/asset-v2/marks/{mark_id}")
async def patch_mark(mark_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.patch_mark(c, mark_id, body))


@api.delete("/asset-v2/marks/{mark_id}")
async def remove_mark(mark_id: str):
    return _write(lambda c: svc.remove_mark(c, mark_id))


# ---- 给 03 分镜反查机位真实坐标
@api.get("/asset-v2/{asset_id}/layout/spots/resolve")
async def resolve_spot(asset_id: str, name: str = ""):
    return _read(lambda c: svc.resolve_spot(c, asset_id, name))
