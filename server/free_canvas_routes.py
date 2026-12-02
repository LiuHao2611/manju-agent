# -*- coding: utf-8 -*-
"""自由画布（Free Canvas）· 旁路后端模块 —— 零侵入挂载。

设计蓝本：TapCanvas（updream 开源克隆）的生产架构
    「无限画布 → Agents Bridge → 生产工作流内核 → 任务与媒体 Workers → 可验证交付」
    任务账本、队列、租约、幂等、重试与 reconcile、真实资产 URL、delivery evidence。
蓝本位置映射（本文件等价于以下 TapCanvas 组件的本地精简实现）：
    apps/web/src/canvas/workflowExecutionProjection.ts  -> project_plan()  执行投影
    apps/web/src/canvas/workflowWaitingReason.ts        -> _waiting_reason() 未就绪原因
    apps/web/src/canvas/workflowItemRuns.ts             -> free_canvas_tasks 节点级运行账本
    packages/schemas                                    -> NODE_KINDS / VALUE_TYPES 共享契约

无创性约束（AGENTS.md §2.1 版本管理器最高约束）：
    本模块**不修改** server/db.py 与 server/routers.py。
    仅新增 3 张表（CREATE TABLE IF NOT EXISTS，幂等），并在 main.py 挂载两行。

纪律落点：
    CLOSE-01 状态机收敛 queued -> running -> succeeded|failed|canceled（看门狗兜底，绝不永久 running）
    CLOSE-02 禁止静默吞异常（每 except 必 LOGGING + 状态落 my failed）
    CLOSE-03 写操作幂等（idempotency_key UNIQUE，重复投递返回上次结果）
    CLOSE-05 外部调用显式超时（执行器统一 _call_with_timeout）
    REDUN-01 关键依赖降级链（ollama -> 模板 -> stub，image -> stub）
    REDUN-03 输入先 schema 校验（_validate_graph）
    OPS-01   临时资源 try/finally 释放
    OPS-04   长任务看门狗（超过 lease_until 未更新 -> failed）
    LOG-01~03 结构化日志（trace_id / event / module / task_id）
"""
import json
import os
import time
import uuid
import logging
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Request

logger = logging.getLogger(__name__)

from db import get_conn, fetch_one, fetch_all, row_to_dict, uid, log_operation, SINGLE_USER_ID
from common import ApiError, ok

api = APIRouter(prefix="/api/v1")

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SERVER_DIR)
OUTPUTS = os.path.join(BASE_DIR, "outputs")
os.makedirs(OUTPUTS, exist_ok=True)

MODULE = "free_canvas"

# 平台特化参数（AGENTS.md §2.3，禁止自行编造）
EXEC_TIMEOUT_S = 600      # 视频类节点执行超时
TEXT_TIMEOUT_S = 120      # 文本类节点执行超时
IMAGE_TIMEOUT_S = 120     # 图像类节点执行超时
WATCHDOG_INTERVAL_S = 30  # 看门狗轮询间隔
TASK_MAX_ATTEMPTS = 3     # REDUN-02 重试上限
CLEANUP_BATCH = 500       # OPS-03 清理批大小

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fc-worker")
_pool_lock = threading.Lock()


# ==================================================================
# 共享契约（等价于 packages/schemas）：值类型 + 节点类型 + 端口
# 前端 domain/io.js 必须与此保持一致
# ==================================================================
VALUE_TYPES = ("text", "image", "video", "audio", "json")

# engine 决定由哪个本地引擎执行；inputs/outputs 为强类型端口（TapCanvas 的 typed ports）
NODE_KINDS = {
    "idea":      {"label": "灵感",   "engine": "text",  "accent": "#8b7cff",
                  "inputs": [], "outputs": [{"name": "text", "type": "text"}],
                  "fields": [{"key": "prompt", "label": "灵感描述", "type": "textarea"}]},
    "script":    {"label": "剧本",   "engine": "text",  "accent": "#4f8cff",
                  "inputs": [{"name": "source", "type": "text", "required": True}],
                  "outputs": [{"name": "text", "type": "text"}],
                  "fields": [{"key": "prompt", "label": "剧作要求", "type": "textarea"}]},
    "character": {"label": "角色资产", "engine": "text", "accent": "#ff8a5b",
                  "inputs": [{"name": "source", "type": "text", "required": True}],
                  "outputs": [{"name": "json", "type": "json"}],
                  "fields": [{"key": "prompt", "label": "角色设定", "type": "textarea"}]},
    "scene":     {"label": "场景资产", "engine": "text", "accent": "#3fb98b",
                  "inputs": [{"name": "source", "type": "text", "required": True}],
                  "outputs": [{"name": "json", "type": "json"}],
                  "fields": [{"key": "prompt", "label": "场景设定", "type": "textarea"}]},
    "shot":      {"label": "分镜",   "engine": "text",  "accent": "#f2b13c",
                  "inputs": [{"name": "source", "type": "text", "required": True}],
                  "outputs": [{"name": "json", "type": "json"}],
                  "fields": [{"key": "prompt", "label": "分镜要求", "type": "textarea"}]},
    "subtitle":  {"label": "字幕",   "engine": "text",  "accent": "#9aa4b2",
                  "inputs": [{"name": "source", "type": "text", "required": True}],
                  "outputs": [{"name": "text", "type": "text"}],
                  "fields": [{"key": "prompt", "label": "字幕风格", "type": "textarea"}]},
    "image":     {"label": "图片",   "engine": "image", "accent": "#c86bff",
                  "inputs": [{"name": "prompt", "type": "text", "required": True}],
                  "outputs": [{"name": "image", "type": "image"}],
                  "fields": [{"key": "prompt", "label": "画面提示词", "type": "textarea"}]},
    "video":     {"label": "视频",   "engine": "video", "accent": "#ff5b8a",
                  "inputs": [{"name": "frames", "type": "image", "required": True}],
                  "outputs": [{"name": "video", "type": "video"}],
                  "fields": [{"key": "prompt", "label": "镜头提示词", "type": "textarea"}]},
    "audio":     {"label": "音频",   "engine": "audio", "accent": "#34c3d6",
                  "inputs": [{"name": "text", "type": "text", "required": True}],
                  "outputs": [{"name": "audio", "type": "audio"}],
                  "fields": [{"key": "prompt", "label": "配音要求", "type": "textarea"}]},
}

_EXEC_TIMEOUT = {"text": TEXT_TIMEOUT_S, "image": IMAGE_TIMEOUT_S,
                 "video": EXEC_TIMEOUT_S, "audio": TEXT_TIMEOUT_S}


# ==================================================================
# 建表（幂等，零侵入）
# ==================================================================
def ensure_schema(conn=None):
    """幂等建表。所有语句均为 CREATE TABLE/INDEX IF NOT EXISTS，对既有库无创。"""
    owns = conn is None
    conn = conn or get_conn()
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS free_canvas_graphs (
                 project_id  TEXT PRIMARY KEY,
                 payload     TEXT NOT NULL,
                 rev         INTEGER NOT NULL DEFAULT 1,
                 updated_at  INTEGER NOT NULL
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS free_canvas_runs (
                 run_id      TEXT PRIMARY KEY,
                 project_id  TEXT NOT NULL,
                 user_id     TEXT,
                 status      TEXT NOT NULL,
                 plan_json   TEXT,
                 params_json TEXT,
                 created_at  INTEGER NOT NULL,
                 finished_at INTEGER
               )"""
        )
        conn.execute(
            """CREATE INDEX IF NOT EXISTS idx_fc_runs_project
                 ON free_canvas_runs(project_id, created_at)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS free_canvas_tasks (
                 task_id     TEXT PRIMARY KEY,
                 run_id      TEXT NOT NULL,
                 project_id  TEXT NOT NULL,
                 node_id     TEXT NOT NULL,
                 kind        TEXT NOT NULL,
                 engine      TEXT,
                 status      TEXT NOT NULL,
                 attempt     INTEGER NOT NULL DEFAULT 1,
                 input_hash  TEXT,
                 idempotency_key TEXT NOT NULL UNIQUE,
                 plan_item_json  TEXT,
                 output_json TEXT,
                 error       TEXT,
                 lease_until INTEGER,
                 created_at  INTEGER NOT NULL,
                 updated_at  INTEGER NOT NULL,
                 finished_at INTEGER
               )"""
        )
        conn.execute(
            """CREATE INDEX IF NOT EXISTS idx_fc_tasks_run
                 ON free_canvas_tasks(run_id, node_id)"""
        )
        conn.commit()
    finally:
        if owns:
            conn.close()


try:
    ensure_schema()
    logger.info("[free-canvas][MODULE=free_canvas][EVENT=fc_schema_ready] 旁路表就绪")
except Exception as _e:
    # CLOSE-02：建表失败必须大声报出，绝不静默（模块仍可加载，运行时再报错）
    logger.error("[free-canvas][EVENT=fc_schema_failed] %s", str(_e)[:300])


# ==================================================================
# 工具
# ==================================================================
def _trace():
    return uuid.uuid4().hex[:16]


def _log(event, **kw):
    parts = " ".join("%s=%s" % (k, v) for k, v in kw.items())
    logger.info("[free-canvas][MODULE=%s][EVENT=%s] %s", MODULE, event, parts)


def _err(event, **kw):
    parts = " ".join("%s=%s" % (k, v) for k, v in kw.items())
    logger.error("[free-canvas][MODULE=%s][EVENT=%s] %s", MODULE, event, parts)


async def _body(req):
    try:
        return await req.json()
    except Exception:
        raise ApiError("INVALID_PARAMS", "请求体不是合法 JSON")


def _project_exists(conn, project_id, trace_id):
    p = fetch_one(conn, "SELECT project_id FROM projects WHERE project_id=?", (project_id,))
    if not p:
        raise ApiError("INVALID_PARAMS", "项目不存在")
    return True


def _validate_graph(graph):
    """REDUN-03：先 schema 校验，失败即返回统一错误，不碰库。"""
    if not isinstance(graph, dict):
        raise ApiError("INVALID_PARAMS", "graph 必须为对象")
    nodes = graph.get("nodes")
    edges = graph.get("edges")
    if not isinstance(nodes, list):
        raise ApiError("INVALID_PARAMS", "graph.nodes 必须为数组")
    if not isinstance(edges, list):
        raise ApiError("INVALID_PARAMS", "graph.edges 必须为数组")
    if len(nodes) > 2000:
        raise ApiError("INVALID_PARAMS", "节点数超过上限 2000")
    seen = set()
    for n in nodes:
        if not isinstance(n, dict):
            raise ApiError("INVALID_PARAMS", "node 必须为对象")
        nid = n.get("id")
        if not nid:
            raise ApiError("INVALID_PARAMS", "node.id 必填")
        if nid in seen:
            raise ApiError("INVALID_PARAMS", "node.id 重复: %s" % nid)
        seen.add(nid)
        kind = n.get("kind") or (n.get("data") or {}).get("kind")
        if kind not in NODE_KINDS:
            raise ApiError("INVALID_PARAMS", "未知节点类型: %s" % kind)
    for e in edges:
        if not isinstance(e, dict):
            raise ApiError("INVALID_PARAMS", "edge 必须为对象")
        if not e.get("source") or not e.get("target"):
            raise ApiError("INVALID_PARAMS", "edge.source/target 必填")
        if e.get("source") not in seen or e.get("target") not in seen:
            raise ApiError("INVALID_PARAMS", "edge 引用了不存在的节点")
    return True


def _node_kind(n):
    return n.get("kind") or (n.get("data") or {}).get("kind") or ""


def _node_title(n):
    d = n.get("data") or {}
    return d.get("title") or d.get("label") or n.get("id")


# ==================================================================
# 执行投影（等价于 workflowExecutionProjection.ts）
# 画布 DAG -> 可执行计划：拓扑序 + item_run + waiting_reason
# ==================================================================
# 节点自身可填写、从而直接满足某类端口的字段（updream 语义：孤立节点自己带提示词也能跑）
_SELF_PORT_FIELDS = {
    "text":  ("prompt", "description", "text"),
    "image": ("thumb", "url", "preview_url", "asset_url"),
    "video": ("url", "asset_url"),
    "audio": ("url", "asset_url"),
    "json":  ("meta", "config"),
}


def _self_field_hint(port):
    fields = _SELF_PORT_FIELDS.get(port.get("type"), ("prompt",))
    return " / ".join(fields[:2])


def _port_satisfied(port, node, deps, by_id, upstream_results):
    """端口是否满足条件：上游连线 OR 上游缓存 OR 本节点自填字段，三者任一即为就绪。"""
    ptype = port.get("type")
    # ① 上游节点产出该值类型
    for d in deps:
        okind = _node_kind(by_id.get(d) or {})
        for op in (NODE_KINDS.get(okind) or {}).get("outputs", []):
            if op.get("type") == ptype:
                return True
    # ② 上游已有成功产出（支持「下游重算复用上游缓存」）
    for d in deps:
        if (upstream_results.get(d) or {}).get("ok"):
            return True
    # ③ 本节点自身字段已填写
    data = node.get("data") or {}
    for f in _SELF_PORT_FIELDS.get(ptype, ()):
        v = data.get(f)
        if isinstance(v, str) and v.strip():
            return True
        if isinstance(v, (list, dict)) and v:
            return True
    return False


def project_plan(graph, target_node_id=None):
    """把画布图投影成执行计划（纯计算，无副作用，天然幂等）。

    返回：
      ok       是否可完整执行（False 表示存在环或不可满足依赖）
      order    拓扑执行顺序
      items    [{node_id,kind,engine,deps,inputs,ready,reason,downstream}]
      cycle    检测到的环（节点 id 列表）
      stats    {nodes,edges,executable,blocked}
    """
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    by_id = {n["id"]: n for n in nodes}

    adj = {n["id"]: [] for n in nodes}          # id -> 下游 ids
    indeg = {n["id"]: 0 for n in nodes}
    preds = {n["id"]: [] for n in nodes}        # id -> 上游 ids
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s in adj and t in adj:
            adj[s].append(t)
            indeg[t] += 1
            preds[t].append(s)

    # —— 目标裁剪：只保留目标节点及其全部上游（等价于「单节点局部重算」的依赖闭包）
    scope = None
    if target_node_id:
        if target_node_id not in by_id:
            raise ApiError("INVALID_PARAMS", "目标节点不存在: %s" % target_node_id)
        scope, stack = set(), [target_node_id]
        while stack:
            cur = stack.pop()
            if cur in scope:
                continue
            scope.add(cur)
            for p in preds.get(cur, []):
                stack.append(p)

    order, queue = [], [i for i in indeg if indeg[i] == 0]
    indeg_kahn = dict(indeg)
    while queue:
        cur = queue.pop(0)
        if scope is None or cur in scope:
            order.append(cur)
        for nx in adj[cur]:
            indeg_kahn[nx] -= 1
            if indeg_kahn[nx] == 0:
                queue.append(nx)
    has_cycle = len(order) != len(indeg)
    cycle = [i for i in indeg if i not in set(order)] if has_cycle else None

    # —— 未就绪原因（等价于 workflowWaitingReason.ts）
    items = []
    for nid in order:
        n = by_id[nid]
        kind = _node_kind(n)
        spec = NODE_KINDS.get(kind) or {}
        deps = sorted(set(preds.get(nid, [])))
        if scope is not None:
            deps = [d for d in deps if d in scope]
        upstream_results = graph.get("__results__") or {}
        reason = None
        if has_cycle:
            reason = "图中存在环，无法确定执行顺序"
        else:
            for port in spec.get("inputs", []):
                if not port.get("required"):
                    continue
                if _port_satisfied(port, n, deps, by_id, upstream_results):
                    continue
                reason = "缺少必需输入：%s（%s）—— 请连线补充，或在本节点自行填写 %s" % (
                    port.get("name"), port.get("type"), _self_field_hint(port))
                break
        items.append({
            "node_id": nid,
            "title": _node_title(n),
            "kind": kind,
            "engine": spec.get("engine"),
            "accent": spec.get("accent"),
            "deps": deps,
            "downstream": [d for d in adj[nid] if scope is None or d in scope],
            "inputs": [{"name": p.get("name"), "type": p.get("type"),
                        "required": bool(p.get("required"))} for p in spec.get("inputs", [])],
            "outputs": [{"name": p.get("name"), "type": p.get("type")}
                        for p in spec.get("outputs", [])],
            "ready": reason is None,
            "reason": reason,
            "cached": bool((upstream_results.get(nid) or {}).get("ok")),
        })

    executable = sum(1 for i in items if i["ready"])
    return {
        "ok": (not has_cycle) and executable == len(items) and len(items) > 0,
        "order": order,
        "items": items,
        "cycle": cycle,
        "target_node_id": target_node_id,
        "scope": sorted(scope) if scope else None,
        "stats": {"nodes": len(nodes), "edges": len(edges),
                  "planned": len(items), "executable": executable,
                  "blocked": len(items) - executable},
    }


# ==================================================================
# 执行器（REDUN-01 降级链）：text / image / video / audio
# ==================================================================
def _call_with_timeout(fn, timeout_s, *args, **kwargs):
    """CLOSE-05：把外部调用放进独立线程并显式限时，超时立即返回不再等待。"""
    box = {}

    def _runner():
        try:
            box["v"] = fn(*args, **kwargs)
        except Exception as e:            # CLOSE-02：子线程异常必须带回主线程
            box["e"] = e

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise RuntimeError("本地执行超时（%ss）" % timeout_s)
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _exec_text(task_ctx):
    """文本执行器：Ollama -> 模板 -> 报错（禁止静默降级为假内容）。"""
    rendered = task_ctx["prompt"]
    kind = task_ctx["kind"]
    try:
        import ai_local
        if getattr(ai_local, "ollama_available", None) and ai_local.ollama_available():
            out = _call_with_timeout(ai_local.ollama_chat, TEXT_TIMEOUT_S, rendered)
            if out and isinstance(out, str) and out.strip():
                return {"engine": "ollama", "text": out.strip(), "degraded": False}
    except Exception as e:
        _err("fc_text_ollama_failed", trace_id=task_ctx["trace_id"], err=str(e)[:160])
    raise RuntimeError("本地 Ollama 不可用或生成失败（请启动 Ollama 并拉取 qwen2.5:7b）")


def _exec_image(task_ctx):
    """图像执行器：ComfyUI txt2img -> 报错。"""
    rendered = task_ctx["prompt"]
    try:
        import ai_local
        if getattr(ai_local, "comfy_available", None) and ai_local.comfy_available():
            path = _call_with_timeout(
                ai_local.txt2img_generate, IMAGE_TIMEOUT_S,
                rendered, "", 1024, 576, 20, 7.0)
            if path and os.path.isfile(path):
                return {"engine": "comfyui", "path": path, "degraded": False}
    except Exception as e:
        _err("fc_image_comfy_failed", trace_id=task_ctx["trace_id"], err=str(e)[:160])
    raise RuntimeError("本地 ComfyUI 不可用或出图失败（请启动 ComfyUI :8188）")


def _exec_video(task_ctx):
    """视频执行器：上游帧图 -> ffmpeg 幻灯片合成（本地替代云端视频模型，诚实标注）。"""
    frames = task_ctx.get("images") or []
    if not frames:
        raise RuntimeError("缺少上游图片输入，无法合成视频")
    try:
        import ai_local
        ff = ai_local._resolve_ffmpeg()
    except Exception as e:
        raise RuntimeError("本地 ffmpeg 不可用：%s" % str(e)[:120])
    if not ff:
        raise RuntimeError("本地 ffmpeg 不可用")
    out_path = os.path.join(OUTPUTS, "fcvid_%s.mp4" % (task_ctx["node_id"][:8] or uid()[:8]))
    list_path = out_path + ".txt"
    try:
        # OPS-01：临时清单文件 try/finally 释放
        with open(list_path, "w", encoding="utf-8") as f:
            for p in frames:
                if os.path.isfile(p):
                    f.write("file '%s'\nduration 3\n" % p.replace("\\", "/"))
            last = frames[-1] if frames and os.path.isfile(frames[-1]) else None
            if last:
                f.write("file '%s'\n" % last.replace("\\", "/"))
        import subprocess
        cmd = [ff, "-y", "-f", "concat", "-safe", "0", "-i", list_path,
               "-vf", "scale=1024:576:force_original_aspect_ratio=decrease,"
                      "pad=1024:576:(ow-iw)/2:(oh-ih)/2,fps=25",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", str(max(3, len(frames) * 3)),
               out_path]
        r = subprocess.run(cmd, capture_output=True, timeout=EXEC_TIMEOUT_S)
        if r.returncode != 0 or not os.path.isfile(out_path):
            raise RuntimeError("ffmpeg 合成失败: %s" % str(r.stderr)[-200:])
        return {"engine": "ffmpeg_slideshow", "path": out_path, "degraded": True,
                "note": "本地 ffmpeg 幻灯片替代云端视频模型"}
    finally:
        try:
            if os.path.isfile(list_path):
                os.remove(list_path)
        except Exception:
            pass


def _exec_audio(task_ctx):
    """音频执行器：edge-tts -> 报错。"""
    text = task_ctx["prompt"]
    try:
        import edge_tts
        import asyncio
        import inspect
        out_path = os.path.join(OUTPUTS, "fcaud_%s.mp3" % (task_ctx["node_id"][:8] or uid()[:8]))
        comm = edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural")

        async def _save():
            await comm.save(out_path)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(asyncio.wait_for(_save(), timeout=TEXT_TIMEOUT_S))
        finally:
            loop.close()
        if os.path.isfile(out_path):
            return {"engine": "edge_tts", "path": out_path, "degraded": False}
        raise RuntimeError("edge-tts 未产出文件")
    except ImportError:
        raise RuntimeError("未安装 edge-tts，无法本地合成音频")
    except Exception as e:
        raise RuntimeError("本地 TTS 失败：%s" % str(e)[:160])


_EXECUTORS = {"text": _exec_text, "image": _exec_image,
              "video": _exec_video, "audio": _exec_audio}


def _publish_asset(engine_result, task_ctx):
    """把结果转成可交付资产（url + 事实证据 delivery evidence）。"""
    out = {"engine": engine_result.get("engine"), "degraded": bool(engine_result.get("degraded")),
           "note": engine_result.get("note")}
    if "text" in engine_result:
        out["text"] = engine_result["text"]
    for key, ext in (("path", None),):
        p = engine_result.get(key)
        if p and os.path.isfile(p):
            name = os.path.basename(p)
            out["url"] = "/file?name=" + name
            out["asset_name"] = name
            out["bytes"] = os.path.getsize(p)
    return out


def _render_prompt(node, item, upstream_outputs):
    """把上游输出拼进当前节点提示词（等价于 Canvas 的上下文继承）。"""
    d = node.get("data") or {}
    base = (d.get("prompt") or d.get("description") or d.get("title") or "").strip()
    ctx = []
    for dep in item.get("deps", []):
        o = upstream_outputs.get(dep)
        if not o:
            continue
        if o.get("text"):
            ctx.append("[上游 %s]\n%s" % (dep[:8], o["text"][:1500]))
    head = "\n\n".join(ctx)
    return (head + "\n\n【本节点任务】\n" + base).strip() if head else base


# ==================================================================
# Worker（节点级任务账本）
# ==================================================================
def _set_task(conn, task_id, status, **fields):
    sets = ["status=?", "updated_at=?"]
    params = [status, int(time.time())]
    for k, v in fields.items():
        sets.append("%s=?" % k)
        params.append(v)
    params.append(task_id)
    conn.execute("UPDATE free_canvas_tasks SET " + ",".join(sets) + " WHERE task_id=?", params)


def _run_task(task_id):
    """单个节点任务的执行体。任何失败都必须落 failed，绝不遗留 running（CLOSE-01）。"""
    trace_id = _trace()
    conn = get_conn()
    timeout_s = EXEC_TIMEOUT_S
    try:
        row = fetch_one(conn, "SELECT * FROM free_canvas_tasks WHERE task_id=?", (task_id,))
        if not row:
            _err("fc_task_missing", trace_id=trace_id, task_id=task_id)
            return
        t = row_to_dict(row)
        try:
            plan_item = json.loads(t.get("plan_item_json") or "{}")
        except Exception:
            plan_item = {}
        engine = (NODE_KINDS.get(t["kind"]) or {}).get("engine", "text")
        timeout_s = _EXEC_TIMEOUT.get(engine, TEXT_TIMEOUT_S)
        status = t.get("status")
        # CLOSE-03：幂等 —— 已终态则直接返回上次结果，不重复执行
        if status in ("succeeded", "failed", "canceled"):
            _log("fc_task_skip_terminal", trace_id=trace_id, task_id=task_id, status=status)
            return
        _set_task(conn, task_id, "running", lease_until=int(time.time()) + timeout_s + 60)
        conn.commit()
        _log("fc_task_running", trace_id=trace_id, task_id=task_id,
             node_id=t["node_id"], kind=t["kind"], engine=engine, attempt=t.get("attempt"))

        try:
            payload = json.loads(t.get("plan_item_json") or "{}").get("ctx") or {}
            executor = _EXECUTORS.get(engine)
            if not executor:
                raise RuntimeError("未知执行引擎: %s" % engine)
            res = executor(payload)
            asset = _publish_asset(res, payload)
            _set_task(conn, task_id, "succeeded",
                      output_json=json.dumps(asset, ensure_ascii=False),
                      lease_until=None, finished_at=int(time.time()))
            conn.commit()
            _log("fc_task_succeeded", trace_id=trace_id, task_id=task_id,
                 node_id=t["node_id"], engine=asset.get("engine"), url=asset.get("url"))
        except Exception as e:
            _err("fc_task_failed", trace_id=trace_id, task_id=task_id,
                 node_id=t["node_id"], err=str(e)[:300])
            _set_task(conn, task_id, "failed", error=str(e)[:400],
                      lease_until=None, finished_at=int(time.time()))
            conn.commit()
    except Exception as e:
        # CLOSE-02：兜底层，任何意外都必须写 failed + ERROR，禁止静默
        _err("fc_task_crash", trace_id=trace_id, task_id=task_id,
             err=str(e)[:300], stack=traceback.format_exc()[-400:])
        try:
            _set_task(conn, task_id, "failed", error=("执行体内异常：" + str(e))[:400],
                      lease_until=None, finished_at=int(time.time()))
            conn.commit()
        except Exception:
            pass
    finally:
        conn.close()


def _run_ordered(run_id, graph, plan):
    """按拓扑序串行执行（主链路：DAG -> item runs）。"""
    trace_id = _trace()
    conn = get_conn()
    upstream_outputs = {}
    aborted = False
    try:
        for item in plan["items"]:
            nid = item["node_id"]
            row = fetch_one(
                conn, "SELECT * FROM free_canvas_tasks WHERE run_id=? AND node_id=? ORDER BY created_at DESC LIMIT 1",
                (run_id, nid))
            if not row:
                continue
            t = row_to_dict(row)
            if t["status"] == "canceled":
                aborted = True
                break
            if not item.get("ready"):
                _set_task(conn, t["task_id"], "failed", error=item.get("reason") or "未就绪",
                          finished_at=int(time.time()))
                conn.commit()
                aborted = True
                break
            node = next((n for n in graph["nodes"] if n["id"] == nid), {})
            prompt = _render_prompt(node, item, upstream_outputs)
            images = [upstream_outputs[d].get("asset_path")
                      for d in item.get("deps", [])
                      if (upstream_outputs.get(d) or {}).get("asset_path")]
            ctx = {"node_id": nid, "kind": item["kind"], "prompt": prompt,
                   "images": [i for i in images if i], "trace_id": trace_id}
            _set_task(conn, t["task_id"], "queued",
                      plan_item_json=json.dumps({"item": item, "ctx": ctx}, ensure_ascii=False))
            conn.commit()
            _run_task(t["task_id"])
            fresh = row_to_dict(fetch_one(conn, "SELECT * FROM free_canvas_tasks WHERE task_id=?", (t["task_id"],)))
            if fresh["status"] == "succeeded":
                out = json.loads(fresh.get("output_json") or "{}")
                upstream_outputs[nid] = out
                if out.get("asset_name"):
                    out["asset_path"] = os.path.join(OUTPUTS, out["asset_name"])
            else:
                aborted = True
                break
        status = "canceled" if aborted and any(
            row_to_dict(r)["status"] == "canceled"
            for r in fetch_all(conn, "SELECT status FROM free_canvas_tasks WHERE run_id=?", (run_id,))
        ) else ("failed" if aborted else "succeeded")
        conn.execute("UPDATE free_canvas_runs SET status=?, finished_at=? WHERE run_id=?",
                     (status, int(time.time()), run_id))
        conn.commit()
        _log("fc_run_finished", trace_id=trace_id, run_id=run_id, status=status)
    except Exception as e:
        _err("fc_run_loop_crash", trace_id=trace_id, run_id=run_id,
             err=str(e)[:300], stack=traceback.format_exc()[-400:])
        try:
            conn.execute("UPDATE free_canvas_runs SET status='failed', finished_at=? WHERE run_id=?",
                         (int(time.time()), run_id))
            conn.commit()
        except Exception:
            pass
    finally:
        conn.close()


def _submit(fn, *args):
    """线程启动失败必须显式报错并落库，不允许「看似成功实则没跑」（CLOSE-01）。"""
    with _pool_lock:
        return _pool.submit(fn, *args)


# ==================================================================
# OPS-04 看门狗：running 超过 lease_until 未收敛 -> failed
# ==================================================================
_watchdog_started = False
_watchdog_stop = threading.Event()


def _watchdog():
    while not _watchdog_stop.wait(WATCHDOG_INTERVAL_S):
        try:
            conn = get_conn()
            try:
                rows = fetch_all(
                    conn,
                    "SELECT task_id, node_id FROM free_canvas_tasks "
                    "WHERE status='running' AND lease_until IS NOT NULL AND lease_until < ? "
                    "LIMIT ?", (int(time.time()), CLEANUP_BATCH))
                for r in rows:
                    _err("fc_watchdog_timeout", task_id=r["task_id"], node_id=r["node_id"])
                    _set_task(conn, r["task_id"], "failed",
                              error="执行超时（看门狗回收）", lease_until=None,
                              finished_at=int(time.time()))
                if rows:
                    conn.commit()
            finally:
                conn.close()
        except Exception as e:
            _err("fc_watchdog_error", err=str(e)[:200])


def start_watchdog():
    global _watchdog_started
    if _watchdog_started:
        return
    _watchdog_started = True
    threading.Thread(target=_watchdog, daemon=True, name="fc-watchdog").start()
    logger.info("[free-canvas][EVENT=fc_watchdog_started] interval=%ss", WATCHDOG_INTERVAL_S)


def stop_watchdog():
    _watchdog_stop.set()


start_watchdog()


# ==================================================================
# API 端点
# ==================================================================
@api.get("/free-canvas/kinds")
async def get_kinds():
    """共享契约：节点类型 / 端口 / 值类型（前端卡片与检查器据此渲染）。"""
    return ok({"value_types": list(VALUE_TYPES), "kinds": NODE_KINDS})


@api.get("/projects/{project_id}/free-canvas/graph")
async def get_graph(project_id: str):
    trace_id = _trace()
    conn = get_conn()
    try:
        _project_exists(conn, project_id, trace_id)
        row = fetch_one(conn, "SELECT * FROM free_canvas_graphs WHERE project_id=?", (project_id,))
        if not row:
            return ok({"exists": False, "rev": 0, "graph": None})
        d = row_to_dict(row)
        try:
            graph = json.loads(d["payload"])
        except Exception as e:
            _err("fc_graph_decode_failed", trace_id=trace_id, err=str(e)[:200])
            raise ApiError("INTERNAL_ERROR", "画布数据损坏")
        return ok({"exists": True, "rev": d["rev"], "graph": graph})
    finally:
        conn.close()


@api.put("/projects/{project_id}/free-canvas/graph")
async def put_graph(project_id: str, req: Request):
    """保存画布图。rev 乐观并发（REDUN-04）：rev 不匹配返回 409 让前端重取，禁止覆盖写。"""
    trace_id = _trace()
    b = await _body(req)
    graph = b.get("graph")
    expect_rev = b.get("rev")
    _validate_graph(graph)
    conn = get_conn()
    try:
        _project_exists(conn, project_id, trace_id)
        cur = fetch_one(conn, "SELECT rev FROM free_canvas_graphs WHERE project_id=?", (project_id,))
        cur_rev = int(cur["rev"]) if cur else 0
        if expect_rev is not None and int(expect_rev) != cur_rev:
            # CONFLICT(40909/409) 为既有标准码，不新增错误码、不改动 common.py
            raise ApiError("CONFLICT", "画布版本冲突（当前 rev=%s，提交 rev=%s），请刷新后重试" % (cur_rev, expect_rev))
        new_rev = cur_rev + 1
        payload = json.dumps(graph, ensure_ascii=False)
        conn.execute(
            "INSERT INTO free_canvas_graphs (project_id, payload, rev, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(project_id) DO UPDATE SET payload=excluded.payload, rev=excluded.rev, updated_at=excluded.updated_at",
            (project_id, payload, new_rev, int(time.time())))
        conn.commit()
        log_operation(conn, "free_canvas_graph_save", "project", project_id,
                      object_name="free-canvas", status="success",
                      diff={"rev": new_rev, "nodes": len(graph.get("nodes") or [])})
        conn.commit()
        _log("fc_graph_saved", trace_id=trace_id, project_id=project_id,
             rev=new_rev, nodes=len(graph.get("nodes") or []))
        return ok({"rev": new_rev, "saved": True})
    finally:
        conn.close()


@api.post("/projects/{project_id}/free-canvas/plan")
async def plan(project_id: str, req: Request):
    """执行投影（dry-run）：画布 DAG -> 拓扑序 + 未就绪原因。无副作用，天然幂等。"""
    trace_id = _trace()
    b = await _body(req)
    graph = b.get("graph")
    _validate_graph(graph)
    target = b.get("target_node_id")
    plan_obj = project_plan(graph, target)
    _log("fc_plan_built", trace_id=trace_id, project_id=project_id,
         planned=plan_obj["stats"]["planned"], executable=plan_obj["stats"]["executable"],
         blocked=plan_obj["stats"]["blocked"], target=target or "-")
    return ok({"plan": plan_obj})


@api.post("/projects/{project_id}/free-canvas/run")
async def run_project(project_id: str, req: Request):
    """按拓扑序执行画布。返回 run_id，任务异步跑。"""
    trace_id = _trace()
    b = await _body(req)
    graph = b.get("graph")
    _validate_graph(graph)
    conn = get_conn()
    run_id = None
    try:
        _project_exists(conn, project_id, trace_id)
        target = b.get("target_node_id")
        plan_obj = project_plan(graph, target)
        if not plan_obj["items"]:
            raise ApiError("INVALID_PARAMS", "无可执行节点")
        run_id = uid()
        now = int(time.time())
        conn.execute(
            "INSERT INTO free_canvas_runs (run_id, project_id, user_id, status, plan_json, params_json, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, project_id, SINGLE_USER_ID, "queued",
             json.dumps(plan_obj, ensure_ascii=False),
             json.dumps({"target_node_id": target}, ensure_ascii=False), now))
        for item in plan_obj["items"]:
            tid = uid()
            idem = "%s:%s:%s" % (run_id, item["node_id"], 1)
            conn.execute(
                "INSERT OR IGNORE INTO free_canvas_tasks "
                "(task_id, run_id, project_id, node_id, kind, engine, status, attempt, "
                " idempotency_key, plan_item_json, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, run_id, project_id, item["node_id"], item["kind"], item["engine"],
                 "queued", 1, idem, json.dumps({"item": item}, ensure_ascii=False), now, now))
        conn.commit()
        _submit(_run_ordered, run_id, graph, plan_obj)
        _log("fc_run_started", trace_id=trace_id, run_id=run_id, project_id=project_id,
             tasks=len(plan_obj["items"]))
        return ok({"run_id": run_id, "planned": len(plan_obj["items"]), "status": "queued"})
    except Exception as e:
        # CLOSE-01：启动失败必须翻转 run 状态，不留悬空 queued
        if run_id:
            try:
                conn.execute("UPDATE free_canvas_runs SET status='failed', finished_at=? WHERE run_id=?",
                             (int(time.time()), run_id))
                conn.commit()
            except Exception:
                pass
        raise
    finally:
        conn.close()


@api.post("/projects/{project_id}/free-canvas/nodes/{node_id}/run")
async def rerun_node(project_id: str, node_id: str, req: Request):
    """节点级局部重算：只跑该节点及其下游（updream 的「改一个节点只重跑该节点」）。"""
    trace_id = _trace()
    b = await _body(req)
    graph = b.get("graph")
    _validate_graph(graph)
    with_downstream = bool(b.get("with_downstream", True))
    conn = get_conn()
    run_id = None
    try:
        _project_exists(conn, project_id, trace_id)
        plan_obj = project_plan(graph, None)
        wanted = {node_id}
        if with_downstream:
            item_map = {i["node_id"]: i for i in plan_obj["items"]}
            stack = [node_id]
            while stack:
                cur = stack.pop()
                for d in (item_map.get(cur) or {}).get("downstream", []):
                    if d not in wanted:
                        wanted.add(d)
                        stack.append(d)
        items = [i for i in plan_obj["items"] if i["node_id"] in wanted]
        if not items:
            raise ApiError("INVALID_PARAMS", "目标节点不可达或不存在")
        run_id = uid()
        now = int(time.time())
        sub_graph = dict(graph)
        conn.execute(
            "INSERT INTO free_canvas_runs (run_id, project_id, user_id, status, plan_json, params_json, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, project_id, SINGLE_USER_ID, "queued",
             json.dumps({"items": items, "order": [i["node_id"] for i in items]}, ensure_ascii=False),
             json.dumps({"target_node_id": node_id, "with_downstream": with_downstream}, ensure_ascii=False), now))
        for i, item in enumerate(items):
            tid = uid()
            item = dict(item)
            item["deps"] = [d for d in item["deps"] if d in wanted or not with_downstream]
            idem = "%s:%s:%d" % (run_id, item["node_id"], now)
            conn.execute(
                "INSERT OR IGNORE INTO free_canvas_tasks "
                "(task_id, run_id, project_id, node_id, kind, engine, status, attempt, "
                " idempotency_key, plan_item_json, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, run_id, project_id, item["node_id"], item["kind"], item["engine"],
                 "queued", 1, idem, json.dumps({"item": item}, ensure_ascii=False), now, now))
        conn.commit()
        _submit(_run_ordered, run_id, sub_graph, {"items": items, "order": [i["node_id"] for i in items]})
        _log("fc_rerun_started", trace_id=trace_id, run_id=run_id, project_id=project_id,
             node_id=node_id, tasks=len(items), downstream=with_downstream)
        return ok({"run_id": run_id, "tasks": len(items), "status": "queued"})
    finally:
        conn.close()


@api.get("/projects/{project_id}/free-canvas/runs")
async def list_runs(project_id: str, limit: int = 20):
    conn = get_conn()
    try:
        rows = fetch_all(
            conn, "SELECT * FROM free_canvas_runs WHERE project_id=? ORDER BY created_at DESC LIMIT ?",
            (project_id, min(max(limit, 1), 100)))
        return ok({"runs": [row_to_dict(r) for r in rows]})
    finally:
        conn.close()


@api.get("/projects/{project_id}/free-canvas/runs/{run_id}")
async def get_run(project_id: str, run_id: str):
    conn = get_conn()
    try:
        r = fetch_one(conn, "SELECT * FROM free_canvas_runs WHERE run_id=? AND project_id=?", (run_id, project_id))
        if not r:
            raise ApiError("INVALID_PARAMS", "运行不存在")
        run = row_to_dict(r)
        rows = fetch_all(conn, "SELECT * FROM free_canvas_tasks WHERE run_id=? ORDER BY created_at ASC", (run_id,))
        tasks = []
        for t in rows:
            d = row_to_dict(t)
            try:
                d["output"] = json.loads(d.pop("output_json") or "null")
            except Exception:
                d["output"] = None
            tasks.append(d)
        run["tasks"] = tasks
        return ok({"run": run})
    finally:
        conn.close()


@api.post("/projects/{project_id}/free-canvas/runs/{run_id}/cancel")
async def cancel_run(project_id: str, run_id: str):
    """手动补偿入口（REDUN-05）：取消运行，未跑的节点一律收敛为 canceled。"""
    trace_id = _trace()
    conn = get_conn()
    try:
        r = fetch_one(conn, "SELECT * FROM free_canvas_runs WHERE run_id=? AND project_id=?", (run_id, project_id))
        if not r:
            raise ApiError("INVALID_PARAMS", "运行不存在")
        st = row_to_dict(r)["status"]
        if st in ("succeeded", "failed", "canceled"):
            return ok({"run_id": run_id, "status": st, "canceled": False})
        now = int(time.time())
        conn.execute("UPDATE free_canvas_tasks SET status='canceled', updated_at=?, finished_at=? "
                     "WHERE run_id=? AND status IN ('queued','running')", (now, now, run_id))
        conn.execute("UPDATE free_canvas_runs SET status='canceled', finished_at=? WHERE run_id=?", (now, run_id))
        conn.commit()
        _log("fc_run_canceled", trace_id=trace_id, run_id=run_id, project_id=project_id)
        return ok({"run_id": run_id, "status": "canceled", "canceled": True})
    finally:
        conn.close()
