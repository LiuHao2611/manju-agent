# -*- coding: utf-8 -*-
"""导出中心 · 路由层（SPEC-DEV-006 T2）。导出只由用户点按钮触发。"""
from routers_core import (  # noqa: F401
    Request,
    api,
    get_conn,
    ok,
)

import export_service as svc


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


@api.get("/projects/{project_id}/export-jobs")
async def list_export_jobs(project_id: str):
    return _read(lambda c: svc.list_jobs(c, project_id))


@api.get("/projects/{project_id}/export-preview")
async def export_preview(project_id: str, purpose: str = "submission"):
    """导出前检查：素材齐备度与会丢项。纯读。"""
    return _read(lambda c: svc.preview(c, project_id, purpose))


@api.post("/projects/{project_id}/export-jobs")
async def create_export_job(project_id: str, request: Request):
    """建任务并入队。真正的 ffmpeg 渲染在后台线程跑。"""
    body = await request.json() if request is not None else {}
    purpose = body.get("purpose", "submission")
    conn = get_conn()
    try:
        job = svc.create_job(conn, project_id, purpose)
        conn.commit()
    finally:
        conn.close()
    svc.start_render(job["job_id"])
    return ok(job)


@api.get("/export-jobs/{job_id}")
async def get_export_job(job_id: str):
    return _read(lambda c: svc.get_job(c, job_id))
