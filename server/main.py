# -*- coding: utf-8 -*-
"""万能短剧 AI 创作平台 · 本地后端（personal_local_only）。

监听 127.0.0.1:7788（SCHEMA_INDEX §1 api_base）。
纯 API 服务：只提供 /api/v1、/file、/docs，不承载任何前端页面。
前端 SPA 由 web_app.py 在 8099 统一托管并反代 /api/v1。

CLOSE-03（日志）：请求中间件记录 method/path/status/耗时/request_id；
未捕获异常与已知 ApiError 均写入 operation_logs(status='failed') 并打印结构化日志，
杜绝静默吞错。
"""
import os
import time
import uuid
import asyncio

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse, FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware

from db import init_db, DB_PATH, get_conn, log_operation, uid, SINGLE_USER_ID
from common import ApiError, envelope, setup_logging, LOG_DIR
import routers
import memoir_routes
import free_canvas_routes
import shadiao_routes
from worker import start as worker_start, stop as worker_stop
from points_engine import reconcile_points
from realtime import handle_ws

logger = setup_logging("backend")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUTS = os.path.join(BASE, "outputs")

app = FastAPI(title="万能短剧 AI 创作平台 · 本地服务", version="1.4-agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

app.include_router(routers.api)
app.include_router(memoir_routes.api)
app.include_router(free_canvas_routes.api)
app.include_router(shadiao_routes.api)


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    """KB §03 §18 实时推送网关入口（任务/视频/通知/积分通道）。"""
    await handle_ws(websocket)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    """CLOSE-03：每个请求绑定 request_id，记录 method/path/status/耗时。"""
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = rid
    start = time.time()
    try:
        response = await call_next(request)
    except Exception as e:
        dur = (time.time() - start) * 1000
        logger.error("[REQ] %s %s -> 500 req_id=%s %.1fms err=%s"
                     % (request.method, request.url.path, rid, dur, e))
        raise
    dur = (time.time() - start) * 1000
    response.headers["x-request-id"] = rid
    logger.info("[REQ] %s %s -> %d req_id=%s %.1fms"
                % (request.method, request.url.path, response.status_code, rid, dur))
    return response


def _log_api_error(path, code, message):
    """CLOSE-03：将失败写入 operation_logs，便于审计追溯。"""
    try:
        conn = get_conn()
        try:
            log_operation(conn, "api_error", "request", None, object_name=path,
                          status="failed", diff={"code": code, "message": str(message)[:300]})
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    rid = getattr(request.state, "request_id", "")
    logger.error("[ERR] ApiError path=%s code=%s msg=%s req_id=%s"
                 % (request.url.path, exc.code, exc.message, rid))
    _log_api_error(request.url.path, exc.code, exc.message)
    return JSONResponse(status_code=exc.http_status,
                        content=envelope(exc.code, None, exc.message, rid))


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    rid = getattr(request.state, "request_id", "")
    logger.error("[ERR] unhandled path=%s err=%s req_id=%s"
                 % (request.url.path, exc, rid))
    _log_api_error(request.url.path, 40001, "系统内部错误: %s" % str(exc)[:200])
    return JSONResponse(status_code=500,
                        content=envelope(40001, None, "系统内部错误: %s" % str(exc)[:200], rid))


@app.on_event("startup")
def on_startup():
    init_db()
    reconcile_points()   # CLOSE-04 启动对账：历史 estimated 行翻为 deducted，防误退膨胀
    worker_start()       # 内部含 CLOSE-01 崩溃恢复（running -> queued）
    _verify_critical_routes()   # CLOSE-/无创性：detect "uvicorn 无 --reload → 新路由不可见" 类部署遗漏


def _verify_critical_routes():
    """启动期自检：核心路由必须在 api.routes 内。
    目的：若开发者加了路由却忘了重启后端（uvicorn 无 --reload），
    启动日志会大声警告，operator 立刻看到「story/expand 404 = 后端未重启」。
    NOTE：这是部署可观测性铁律，不破坏业务（仅读 + WARN，不 fail-fast）。"""
    from fastapi.routing import APIRoute
    # 关键路由清单：每次新增 endpoint 后必须同步加入这里一份
    critical = {
        "POST /api/v1/projects/{project_id}/story/expand": lambda r: r.path == "/api/v1/projects/{project_id}/story/expand",
        "POST /api/v1/projects/{project_id}/extract-assets": lambda r: r.path == "/api/v1/projects/{project_id}/extract-assets",
        "POST /api/v1/projects/{project_id}/p3-review": lambda r: r.path == "/api/v1/projects/{project_id}/p3-review",
        # 自由画布（旁路模块 free_canvas_routes）
        "GET /api/v1/projects/{project_id}/free-canvas/graph": lambda r: r.path == "/api/v1/projects/{project_id}/free-canvas/graph",
        "GET /api/v1/projects/{project_id}/story/version": lambda r: r.path == "/api/v1/projects/{project_id}/story/version",
        "POST /api/v1/projects/{project_id}/story/commit": lambda r: r.path == "/api/v1/projects/{project_id}/story/commit",
        "POST /api/v1/assets/{asset_id}/reference-set/generate-batch": lambda r: r.path == "/api/v1/projects/{project_id}/assets/reference-set/generate-batch",
        # 沙雕动画（旁路模块 shadiao_routes，纯手搓零模型）
        "GET /api/v1/shadiao/meta": lambda r: r.path == "/api/v1/shadiao/meta",
        "GET /api/v1/shadiao/manifest": lambda r: r.path == "/api/v1/shadiao/manifest",
        "GET /api/v1/shadiao/storyboards": lambda r: r.path == "/api/v1/shadiao/storyboards",
        # 沙雕 V1.0 渲染管线
        "POST /api/v1/shadiao/render": lambda r: r.path == "/api/v1/shadiao/render",
        "GET /api/v1/shadiao/render/{render_id}": lambda r: r.path == "/api/v1/shadiao/render/{render_id}",
        "GET /api/v1/shadiao/render/compositions": lambda r: r.path == "/api/v1/shadiao/render/compositions",
    }
    # 附加路由模块（ memoir / free-canvas 等旁路模块不在 routers.api 内，必须一并纳入）
    try:
        import routers as _r
        import memoir_routes as _mr
        import free_canvas_routes as _fcr
        import shadiao_routes as _shr
        registered = list(_r.api.routes) + list(_mr.api.routes) + list(_fcr.api.routes) + list(_shr.api.routes)
    except Exception as e:
        logger.warning("[ROUTE-AUDIT] cannot read api.routes: %s" % e)
        return
    missing = [name for name, pred in critical.items() if not any(pred(r) for r in registered if isinstance(r, APIRoute))]
    if missing:
        logger.warning("[ROUTE-AUDIT] %d/%d critical routes NOT registered — backend may be running stale code, RESTART needed:"
                       % (len(missing), len(critical)))
        for m in missing:
            logger.warning("  ✗ %s" % m)
    else:
        logger.info("[ROUTE-AUDIT] OK: all %d critical routes registered" % len(critical))


@app.on_event("shutdown")
def on_shutdown():
    worker_stop()


# ---- 缩略图（2026-09-26 历史网格优化） ------------------------------------
# 历史网格一次渲染 40 张。此前 img src 直指磁盘原图：实测单张平均 5.2MB（最大 9.2MB），
# 一页 40 张 = 201.6MB，浏览器并发只有 6 条、单张还要解码 —— 就是「进页面空格子一片」的根因。
# 加 ?thumb=<size> 后：Pillow 生成缩略图落盘 outputs/thumbs/，之后直接回缩略图
# （实测 ~60KB/张，一页 ≈2.4MB，约 84 倍），点开大图预览仍走原图 /file。
# 语义边界：只影响带 thumb 的调用；不带 thumb 时行为与之前完全一致，
# 生图 / 预览弹窗 / 参考图 / 回收站恢复等消费方零影响。
THUMB_SIZES = (256, 512, 768)          # 白名单：防止任意尺寸导致磁盘填充
THUMB_DIR = os.path.join(OUTPUTS, "thumbs")
THUMB_MAX_SRC_BYTES = 64 * 1024 * 1024  # 超大原图跳过缩略图，避免无谓读写放大
THUMB_TTL_DAYS = 30                     # OPS-02：缩略图是可重建缓存，声明 TTL 与清理者


def thumbnail_path(src_path, size):
    """缩略图落盘路径：<size>_<原文件名去扩展>.webp。

    必须带 .webp 后缀：FastAPI 的 FileResponse 按扩展名猜 Content-Type，
    若沿用原图后缀（512_xxx.png）会回 image/png，浏览器可能用 PNG 解码器
    去解 WebP 导致图片挂掉。原文件名保留便于排查与人工核对。
    """
    stem = os.path.splitext(os.path.basename(src_path))[0]
    return os.path.join(THUMB_DIR, "%d_%s.webp" % (size, stem))


def build_thumbnail(src_path, size):
    """生成缩略图：先写 .part 再 os.replace 原子替换（幂等，且并发下不会读到半张图）。

    任何异常都返回 None，由调用方降级回原图 —— 缩略图只是加速手段，不能让图片打不开。
    """
    try:
        from PIL import Image
    except Exception as e:
        logger.warning("[THUMB] pillow unavailable, fallback original: %s", e)
        return None
    dst = thumbnail_path(src_path, size)
    # part 必须在 try 之前算好：若放到 makedirs 之后，makedirs 抛错时 except 分支
    # 会引用到未绑定的 part → UnboundLocalError 被内层 except 静默吞掉（CLOSE-02）。
    part = dst + ".part"
    try:
        os.makedirs(THUMB_DIR, exist_ok=True)
        with Image.open(src_path) as im:
            im.thumbnail((size, size), Image.LANCZOS)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            # method=2（而非默认的 4/6）：实测同画质档下 WebP 编码 73~105ms → 26ms，
            # 快 2~4 倍且文件更小（512px 缩略图上肉眼无差异）。首次进页面 40 张
            # 并发生成是「打开慢」的主因之一，这里省的是实打实的墙钟。
            im.save(part, format="WEBP", quality=80, method=2)
        os.replace(part, dst)  # 原子替换：并发下不会读到半张图
        return dst
    except Exception as e:
        # CLOSE-02：禁止静默吞异常 —— 降级回原图必须留痕
        logger.warning("[THUMB] build_failed name=%s size=%s err=%s -> fallback original",
                       os.path.basename(src_path), size, e)
        try:
            if os.path.exists(part):
                os.remove(part)
        except Exception:
            pass
        return None


def purge_thumbnails(older_than_days=THUMB_TTL_DAYS, batch=500):
    """清理过期缩略图（OPS-02 声明的清理者；幂等、分批 ≤500，可安全重复调用）。

    缩略图是可重建缓存，删除它只会让下次访问重新生成一次，不影响数据正确性。
    返回删除数量。接入定时清理时直接调用本函数即可。
    """
    import time as _t
    if not os.path.isdir(THUMB_DIR):
        return 0
    cutoff = _t.time() - older_than_days * 86400
    removed = 0
    for fn in os.listdir(THUMB_DIR):
        fp = os.path.join(THUMB_DIR, fn)
        try:
            if not fn.endswith(".webp") or not os.path.isfile(fp):
                continue
            if os.path.getmtime(fp) < cutoff:
                os.remove(fp)
                removed += 1
                if removed >= batch:
                    break
        except Exception:
            continue
    return removed


# 输出文件（视频/图）：result_url = /file?name=xxx
@app.get("/file")
async def serve_file(name: str, request: Request, thumb: int = 0):
    # 防目录穿越
    safe = os.path.basename(name)
    p = os.path.join(OUTPUTS, safe)
    # 兼容 routers_compiled 等以 server/ 为 BASE 写入 server/outputs/ 的历史文件
    if not os.path.isfile(p):
        p = os.path.join(BASE, "server", "outputs", safe)
    if not os.path.isfile(p):
        p = os.path.join(BASE, "server", ".uploads", safe)
    # 参考图集（P1 M2 / 角色卡标准肖像 / IP-Adapter 输入）落盘于 server/outputs/references/，
    # 此前 /file 不搜索该子目录 → 参考图 404（界面「无图却显示512维」的根因之一）。补齐搜索。
    if not os.path.isfile(p):
        p = os.path.join(BASE, "server", "outputs", "references", safe)
    if not os.path.isfile(p):
        logger.warning("[FILE] 404 name=%s tried=%s ua=%s" % (safe, p, request.headers.get("User-Agent", "-")))
        return JSONResponse(status_code=404, content=envelope(40001, None, "文件不存在"))
    # 缩略图：尺寸必须落在白名单内；原图超大时跳过；生成失败一律降级回原图。
    if thumb in THUMB_SIZES and os.path.getsize(p) <= THUMB_MAX_SRC_BYTES:
        tp = thumbnail_path(p, thumb)
        try:
            # 幂等：缩略图存在且不比原图旧 → 直接命中缓存
            if os.path.isfile(tp) and os.path.getmtime(tp) >= os.path.getmtime(p):
                return FileResponse(tp)
        except OSError as e:
            logger.warning("[THUMB] stat_failed name=%s err=%s -> rebuild", safe, e)
        # 必须放线程池：build_thumbnail 是 CPU 密集的 Pillow 同步编码（实测单张
        # 数十~数百 ms）。在 async def 里直接调用会**阻塞整个事件循环** ——
        # 首次进页面 40 张并发时会把列表接口/其它请求全部拖住（用户看到「一卡一卡」）。
        # 实测修复前：滚动到底触发 30 张批量生成时后端其它请求排队，P95 达 85.8ms、最长 372ms。
        built = await asyncio.to_thread(build_thumbnail, p, thumb)
        if built:
            return FileResponse(built)
    logger.info("[FILE] 200 name=%s path=%s bytes=%d ua=%s" % (
        safe, p, os.path.getsize(p), request.headers.get("User-Agent", "-")))
    return FileResponse(p)


# Prometheus 监控指标端点（手册 §7.2）。目标机由 Prometheus 抓取 :7788/metrics。
@app.get("/metrics")
async def metrics_endpoint():
    from metrics import metrics_response
    data, ctype = metrics_response()
    return Response(content=data, media_type=ctype)


if __name__ == "__main__":
    import uvicorn
    # ws="wsproto"：uvicorn 0.52 默认 auto 走 sans-io 实现，与 websockets 17 的
    # ServerProtocol API 不兼容 → /ws 握手返回 404（悬浮球订阅收不到导演事件）。
    # wsproto 为纯 Python 实现，独立于 websockets 版本，握手稳定。
    uvicorn.run(app, host="127.0.0.1", port=7788, log_level="info", ws="wsproto")
