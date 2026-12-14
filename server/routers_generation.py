# -*- coding: utf-8 -*-
"""生成中心 v2 · 路由层（SPEC-DEV-004 T1）。

控制器只做解析 / 调用服务 / 格式化；不写业务规则，不触发模型调用。
"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import generation_service as svc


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


@api.get("/projects/{project_id}/gen-tasks")
async def list_gen_tasks(project_id: str, status: str = None):
    return _read(lambda c: svc.list_tasks(c, project_id, status))


@api.get("/projects/{project_id}/gen-stats")
async def gen_stats(project_id: str):
    return _read(lambda c: svc.stats(c, project_id))


@api.post("/projects/{project_id}/gen-preview")
async def preview_generation(project_id: str, request: Request):
    """提交前确认面板：纯预览，不写库、不调用模型。"""
    body = await request.json()
    return _read(lambda c: svc.prepare_batch(
        c, project_id,
        shot_ids=body.get("shot_ids") or [],
        model_name=body.get("model_name"),
    ))


@api.post("/projects/{project_id}/gen-tasks")
async def create_gen_task(project_id: str, request: Request):
    """只建 draft（待确认），绝不自动确认或调用模型。"""
    body = await request.json()
    return _write(lambda c: svc.create_draft(
        c, project_id,
        shot_id=body.get("shot_id", ""),
        fields=body,
        user=body.get("user", ""),
    ))


@api.post("/gen-tasks/{task_id}/confirm")
async def confirm_gen_task(task_id: str, request: Request):
    """人工确认——这是进入排队的唯一硬门槛。"""
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.confirm_task(c, task_id, body.get("user", "")))


@api.post("/gen-tasks/{task_id}/transition")
async def transition_gen_task(task_id: str, request: Request):
    """状态流转。由你手动触发；本端点不调用任何生成模型。"""
    body = await request.json()
    return _write(lambda c: svc.transition(
        c, task_id, body.get("to", ""), body.get("reason", "")
    ))


@api.post("/gen-tasks/{task_id}/cost")
async def record_gen_cost(task_id: str, request: Request):
    body = await request.json()
    return _write(lambda c: svc.record_cost(
        c, task_id,
        amount=body.get("amount", 0),
        is_failed=body.get("is_failed", False),
        note=body.get("note", ""),
    ))


@api.post("/gen-tasks/{task_id}/retry")
async def retry_gen_task(task_id: str, request: Request):
    body = await request.json() if request is not None else {}
    return _write(lambda c: svc.retry_task(c, task_id, body.get("user", "")))


@api.get("/gen-tasks/{task_id}")
async def get_gen_task(task_id: str):
    return _read(lambda c: svc.get_task(c, task_id))
