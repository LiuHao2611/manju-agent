# -*- coding: utf-8 -*-
"""后期时间线 v2 · 路由层（SPEC-DEV-006 T1）。

只读模块：时间线由镜与台词现算，不写库，因此没有 _write。
"""
from routers_core import (  # noqa: F401
    api,
    get_conn,
    ok,
)

import timeline_service as tl


def _read(fn):
    conn = get_conn()
    try:
        return ok(fn(conn))
    finally:
        conn.close()


@api.get("/script/episodes/{episode_id}/timeline")
async def script_episode_timeline(episode_id: str):
    return _read(lambda c: tl.build_timeline(c, episode_id))


@api.get("/script/episodes/{episode_id}/export-check")
async def script_export_check(episode_id: str):
    return _read(lambda c: tl.export_check(c, episode_id))
