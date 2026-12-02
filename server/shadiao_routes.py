# -*- coding: utf-8 -*-
"""沙雕动画 · 路由（旁路模块，仿 memoir_routes 模式，设计文档 §3）

统一前缀 /api/v1/shadiao；纯手搓零模型。V0.1 端点全集：
meta / manifest / assets(CRUD+upload) / storyboards(CRUD+duplicate+CSV) / settings / 状态三件套。
V0.2/V1.0 端点（upload-sessions/batch/render 等）按手册 §10 排期，不提前实现。
"""
import io
import json
import logging
import os
import time

from fastapi import APIRouter, Request, UploadFile, File

logger = logging.getLogger(__name__)

from db import get_conn, fetch_one, fetch_all, row_to_dict, uid, log_operation
from common import ApiError, ok
from features import shadiao_lib as lib
from features import shadiao_render

api = APIRouter(prefix="/api/v1/shadiao")

_META_ACTIONS = ("shadiao_create", "shadiao_update", "shadiao_delete")


async def _body(req: Request):
    try:
        cl = req.headers.get("content-length")
        if cl in (None, "0"):
            return {}
        return await req.json()
    except Exception:
        raise ApiError("INVALID_PARAMS", "请求体不是合法 JSON")


# ================= M2：meta + manifest =================
@api.get("/meta")
async def get_meta():
    conn = get_conn()
    try:
        asset_count = fetch_one(conn, "SELECT COUNT(*) AS n FROM shadiao_assets")["n"] or 0
        sb_count = fetch_one(conn, "SELECT COUNT(*) AS n FROM shadiao_storyboards")["n"] or 0
        favs = lib.read_state(conn, "favs")
        fav_count = len(favs.get("ids") or [])
        man = lib.load_manifest()
        return ok({
            "name": "沙雕动画创作",
            "version": "0.1.0",
            "manifestVersion": (man or {}).get("version") or "unknown",
            "stats": {"assets": asset_count, "storyboards": sb_count, "favs": fav_count},
        })
    finally:
        conn.close()


@api.get("/manifest")
async def get_manifest():
    man = lib.load_manifest()
    if man is None:
        raise ApiError("SHADIAO_NOT_FOUND", "manifest.json 缺失或不可读（scripts/gen_shadiao_manifest.py 生成）")
    return ok(man)


# ================= M3：素材 CRUD + 上传 =================
@api.get("/assets")
async def list_assets():
    conn = get_conn()
    try:
        rows = fetch_all(conn, "SELECT * FROM shadiao_assets ORDER BY created_at DESC")
        return ok({"assets": [lib.clean_asset(r) for r in rows]})
    finally:
        conn.close()


@api.post("/assets")
async def create_asset(req: Request):
    b = await _body(req)
    lib.validate_asset_fields(b)
    conn = get_conn()
    try:
        aid = "sd_user_%d" % int(time.time() * 1000)
        data = lib.asset_from_api(b)
        conn.execute(
            """INSERT INTO shadiao_assets
               (asset_id, category, name, tags, license, license_note, file, thumb,
                width, height, duration, source, is_user, parts, wardrobe, fx_kit)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)""",
            (aid, data.get("category", "prop"), data.get("name", ""),
             data.get("tags", "[]"), data.get("license", "self-made"),
             data.get("license_note", "") or "", data.get("file", "") or "",
             data.get("thumb", "") or "", int(data.get("width") or 0),
             int(data.get("height") or 0), data.get("duration"),
             data.get("source", "") or "",
             data.get("parts", "[]"), data.get("wardrobe", "[]"), data.get("fx_kit", "[]")))
        lib._commit(conn)
        row = fetch_one(conn, "SELECT * FROM shadiao_assets WHERE asset_id=?", (aid,))
        log_operation(conn, "shadiao_create", "shadiao_asset", aid, object_name=data.get("name", ""))
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"asset": lib.clean_asset(row)})
    finally:
        conn.close()


@api.put("/assets/{asset_id}")
async def update_asset(asset_id: str, req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "素材不存在")
        lib.validate_asset_fields(b, partial=True)
        data = lib.asset_from_api(b)
        fields, params = [], []
        for col, v in data.items():
            if col == "category":
                fields.append("category=?"); params.append(v)
            elif col == "name":
                fields.append("name=?"); params.append(v)
            elif col == "license":
                fields.append("license=?"); params.append(v)
            elif col == "license_note":
                fields.append("license_note=?"); params.append(str(v or ""))
            elif col == "file":
                fields.append("file=?"); params.append(str(v or ""))
            elif col == "thumb":
                fields.append("thumb=?"); params.append(str(v or ""))
            elif col == "width":
                fields.append("width=?"); params.append(int(v or 0))
            elif col == "height":
                fields.append("height=?"); params.append(int(v or 0))
            elif col == "duration":
                fields.append("duration=?"); params.append(v)
            elif col == "source":
                fields.append("source=?"); params.append(str(v or ""))
            elif col in ("tags", "parts", "wardrobe", "fx_kit"):
                fields.append(col + "=?"); params.append(v)
        if fields:
            conn.execute("UPDATE shadiao_assets SET " + ",".join(fields) + ", updated_at=? WHERE asset_id=?",
                         params + [int(time.time()), asset_id])
            lib._commit(conn)
        row = fetch_one(conn, "SELECT * FROM shadiao_assets WHERE asset_id=?", (asset_id,))
        log_operation(conn, "shadiao_update", "shadiao_asset", asset_id, object_name=row["name"])
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"asset": lib.clean_asset(row)})
    finally:
        conn.close()


@api.delete("/assets/{asset_id}")
async def delete_asset(asset_id: str, req: Request):
    b = {}
    try:
        b = await _body(req)
    except Exception:
        pass
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_assets WHERE asset_id=?", (asset_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "素材不存在")
        name = row["name"]
        file_url = row.get("file") or ""
        conn.execute("DELETE FROM shadiao_assets WHERE asset_id=?", (asset_id,))
        lib._commit(conn)
        # 可选连带删文件：仅删 outputs/shadiao/ 下上传产物（官方素材不动）
        delete_file = b.get("deleteFile") or (req.query_params.get("deleteFile") == "1")
        if delete_file and file_url.startswith("/file?name=shadiao/"):
            rel = file_url.split("name=", 1)[-1]
            p = os.path.join(lib.OUTPUTS, rel)
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        log_operation(conn, "shadiao_delete", "shadiao_asset", asset_id, object_name=name)
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"deleted": True})
    finally:
        conn.close()


@api.post("/assets/upload")
async def upload_asset(file: UploadFile = File(...), category: str = ""):
    data = await file.read()
    url, ext, sha = lib.handle_upload(file.filename or "", data, category)
    return ok({"file": url, "thumb": url, "ext": ext, "hash": sha,
               "size": len(data)})


# ================= M4：分镜草稿 =================
@api.get("/storyboards")
async def list_storyboards():
    conn = get_conn()
    try:
        rows = fetch_all(conn, "SELECT * FROM shadiao_storyboards ORDER BY updated_at DESC")
        return ok({"storyboards": [lib.clean_storyboard(r, with_rows=False) for r in rows]})
    finally:
        conn.close()


def _empty_row(conn):
    s = lib.get_settings(conn)
    return {"shotNo": 1, "shot": "中景", "desc": "", "chars": [], "expressions": [],
            "lines": "", "sfx": [], "bgm": "", "dur": s["defaultDur"], "effect": ""}


@api.post("/storyboards")
async def create_storyboard(req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        sid = "sb_%d" % int(time.time() * 1000)
        title = (b.get("title") or "").strip() or "未命名草稿"
        rows = b.get("rows")
        if rows is None:
            rows = [_empty_row(conn)]
        if not isinstance(rows, list):
            raise ApiError("SHADIAO_BAD_PARAMS", "rows 必须为数组")
        conn.execute("INSERT INTO shadiao_storyboards (storyboard_id, title, rows) VALUES (?,?,?)",
                     (sid, title, json.dumps(rows, ensure_ascii=False)))
        lib._commit(conn)
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (sid,))
        log_operation(conn, "shadiao_create", "shadiao_storyboard", sid, object_name=title)
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"storyboard": lib.clean_storyboard(row)})
    finally:
        conn.close()


@api.get("/storyboards/{storyboard_id}")
async def get_storyboard(storyboard_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
        return ok({"storyboard": lib.clean_storyboard(row)})
    finally:
        conn.close()


@api.put("/storyboards/{storyboard_id}")
async def update_storyboard(storyboard_id: str, req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
        fields, params = [], []
        if "title" in b:
            fields.append("title=?"); params.append((b["title"] or "").strip() or "未命名草稿")
        if "rows" in b:
            if not isinstance(b["rows"], list):
                raise ApiError("SHADIAO_BAD_PARAMS", "rows 必须为数组")
            fields.append("rows=?"); params.append(json.dumps(b["rows"], ensure_ascii=False))
        if "active" in b:
            fields.append("active=?"); params.append(1 if b["active"] else 0)
        if not fields:
            raise ApiError("SHADIAO_BAD_PARAMS", "无可更新字段")
        conn.execute("UPDATE shadiao_storyboards SET " + ",".join(fields) + ", updated_at=? WHERE storyboard_id=?",
                     params + [int(time.time()), storyboard_id])
        lib._commit(conn)
        # active 唯一性：置当前为 active 时，其余行清零
        if "active" in b and b["active"]:
            conn.execute("UPDATE shadiao_storyboards SET active=0 WHERE storyboard_id<>?", (storyboard_id,))
            lib._commit(conn)
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        log_operation(conn, "shadiao_update", "shadiao_storyboard", storyboard_id, object_name=row["title"])
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"storyboard": lib.clean_storyboard(row)})
    finally:
        conn.close()


@api.delete("/storyboards/{storyboard_id}")
async def delete_storyboard(storyboard_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
        conn.execute("DELETE FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        lib._commit(conn)
        log_operation(conn, "shadiao_delete", "shadiao_storyboard", storyboard_id, object_name=row["title"])
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"deleted": True})
    finally:
        conn.close()


@api.post("/storyboards/{storyboard_id}/duplicate")
async def duplicate_storyboard(storyboard_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
        sid = "sb_%d" % int(time.time() * 1000)
        conn.execute("INSERT INTO shadiao_storyboards (storyboard_id, title, rows) VALUES (?,?,?)",
                     (sid, (row["title"] or "") + "（副本）", row["rows"]))
        lib._commit(conn)
        new = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (sid,))
        log_operation(conn, "shadiao_create", "shadiao_storyboard", sid, object_name=new["title"])
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"storyboard": lib.clean_storyboard(new)})
    finally:
        conn.close()


@api.post("/storyboards/import-csv")
async def import_csv(req: Request):
    b = await _body(req)
    csv_text = b.get("csv")
    if csv_text is None:
        raise ApiError("SHADIAO_BAD_PARAMS", "csv 必填")
    conn = get_conn()
    try:
        try:
            rows = lib.csv_to_rows(csv_text, default_dur=lib.get_settings(conn)["defaultDur"])
        except Exception as e:
            raise ApiError("SHADIAO_CSV_BAD", "CSV 解析失败: %s" % str(e)[:120])
        if not rows:
            raise ApiError("SHADIAO_CSV_BAD", "CSV 无有效数据行（需含表头）")
        mode = b.get("mode", "replace")
        target = b.get("target") or b.get("storyboardId")
        if mode == "append" and target:
            row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (target,))
            if not row:
                raise ApiError("SHADIAO_NOT_FOUND", "目标草稿不存在")
            existing = lib._clean_json(row["rows"], [])
            existing.extend(rows)
            conn.execute("UPDATE shadiao_storyboards SET rows=?, updated_at=? WHERE storyboard_id=?",
                         (json.dumps(existing, ensure_ascii=False), int(time.time()), target))
            lib._commit(conn)
            out = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (target,))
            log_operation(conn, "shadiao_update", "shadiao_storyboard", target, object_name=out["title"])
            lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
            return ok({"storyboard": lib.clean_storyboard(out), "imported": len(rows)})
        # replace：新建草稿承载导入数据
        sid = "sb_%d" % int(time.time() * 1000)
        conn.execute("INSERT INTO shadiao_storyboards (storyboard_id, title, rows) VALUES (?,?,?)",
                     (sid, "CSV 导入 %s" % time.strftime("%m-%d %H:%M"), json.dumps(rows, ensure_ascii=False)))
        lib._commit(conn)
        out = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (sid,))
        log_operation(conn, "shadiao_create", "shadiao_storyboard", sid, object_name=out["title"])
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok({"storyboard": lib.clean_storyboard(out), "imported": len(rows)})
    finally:
        conn.close()


@api.get("/storyboards/{storyboard_id}/export-csv")
async def export_csv(storyboard_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
        rows = lib._clean_json(row["rows"], [])
        csv_text = lib.rows_to_csv(rows)
        from fastapi.responses import Response
        from urllib.parse import quote
        safe = re_sub_safe(row["title"] or "草稿")
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=\"storyboard.csv\"; filename*=UTF-8''%s" % quote(safe)})
    finally:
        conn.close()


def re_sub_safe(title):
    import re
    return re.sub(r"[^\w\u4e00-\u9fff-]", "_", title)[:40]


# ================= M4：设置 + 状态三件套 =================
# ================= V1.0：渲染管线（设计文档 §6；纯 ffmpeg 拼贴，零模型） =================
@api.get("/render/compositions")
async def list_compositions():
    return ok({"compositions": shadiao_render._COMPOSITIONS})


@api.post("/render")
async def create_render(req: Request):
    b = await _body(req)
    sb_id = b.get("storyboardId") or b.get("storyboard_id")
    if not sb_id:
        raise ApiError("SHADIAO_BAD_PARAMS", "storyboardId 必填")
    composition = b.get("composition") or "default"
    width = int(b.get("width") or 1920)
    height = int(b.get("height") or 1080)
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT storyboard_id FROM shadiao_storyboards WHERE storyboard_id=?", (sb_id,))
    finally:
        conn.close()
    if not row:
        raise ApiError("SHADIAO_NOT_FOUND", "草稿不存在")
    render_id = shadiao_render.start_render(sb_id, composition, width, height)
    conn2 = get_conn()
    try:
        log_operation(conn2, "shadiao_create", "shadiao_render", render_id)
        lib._commit(conn2)
    finally:
        conn2.close()
    return ok({"render": {"renderId": render_id, "status": "queued"}})


@api.get("/render/{render_id}")
async def get_render(render_id: str):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_render_tasks WHERE render_id=?", (render_id,))
        if not row:
            raise ApiError("SHADIAO_NOT_FOUND", "渲染任务不存在")
        d = dict(row)
        d["renderId"] = d.pop("render_id")
        d["storyboardId"] = d.pop("storyboard_id")
        d["resultUrl"] = d.pop("result_url")
        d["errorMessage"] = d.pop("error_message")
        d["cancelFlag"] = bool(d.pop("cancel_flag"))
        d["createdAt"] = d.pop("created_at")
        d["updatedAt"] = d.pop("updated_at")
        d["finishedAt"] = d.pop("finished_at")
        return ok({"render": d})
    finally:
        conn.close()


@api.post("/render/{render_id}/cancel")
async def cancel_render(render_id: str):
    conn = get_conn()
    try:
        ok_flag = shadiao_render.cancel_render(render_id)
        if not ok_flag:
            raise ApiError("SHADIAO_NOT_FOUND", "渲染任务不存在")
        log_operation(conn, "shadiao_update", "shadiao_render", render_id)
        lib._commit(conn)
        return ok({"cancelled": True})
    finally:
        conn.close()


@api.get("/settings")
async def get_settings():
    conn = get_conn()
    try:
        return ok(lib.get_settings(conn))
    finally:
        conn.close()


@api.put("/settings")
async def put_settings(req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        out = lib.save_settings(conn, b)
        log_operation(conn, "shadiao_update", "shadiao_settings", "1")
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok(out)
    finally:
        conn.close()


def _state_get(kind):
    conn = get_conn()
    try:
        return ok(lib.read_state(conn, kind))
    finally:
        conn.close()


def _state_put(kind, req):
    """同步包装（FastAPI 内直接 await _body）：见下方各端点内联实现。"""
    raise NotImplementedError


@api.get("/pipeline-done")
async def get_pipeline_done():
    return _state_get("pipeline_done")


@api.put("/pipeline-done")
async def put_pipeline_done(req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        payload = lib.write_state(conn, "pipeline_done", b)
        log_operation(conn, "shadiao_update", "shadiao_state", "pipeline_done")
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok(payload)
    finally:
        conn.close()


@api.get("/favs")
async def get_favs():
    return _state_get("favs")


@api.put("/favs")
async def put_favs(req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        payload = lib.write_state(conn, "favs", b)
        log_operation(conn, "shadiao_update", "shadiao_state", "favs")
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok(payload)
    finally:
        conn.close()


@api.get("/publish-check")
async def get_publish_check():
    return _state_get("publish_check")


@api.put("/publish-check")
async def put_publish_check(req: Request):
    b = await _body(req)
    conn = get_conn()
    try:
        payload = lib.write_state(conn, "publish_check", b)
        log_operation(conn, "shadiao_update", "shadiao_state", "publish_check")
        lib._commit(conn)  # 审计日志与业务写同事务提交（CLOSE-03）
        return ok(payload)
    finally:
        conn.close()
