# -*- coding: utf-8 -*-
"""生成任务 Worker：后台线程消费 generation_tasks 队列。

状态机：queued → running → succeeded / failed（failed 可 retrying）。
成功：settle 积分、写 result_url、推送消息；失败：refund 积分、写 error_code。

CLOSE-01（闭环）：
  - 启动时复位崩溃遗留的 running 任务为 queued（崩溃恢复）；
  - 看门狗将长时间无进展的 running 任务判定 failed（避免永久卡死阻塞队列）；
  - _serve_one 外包 try，意外异常也标记 failed，绝不遗留永久 running。
"""
import os
import re
import threading
import time
import json
import random
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

from db import get_conn, fetch_one, fetch_all, row_to_dict, uid, log_operation, push_message
from common import ApiError
from points_engine import settle, refund
from ai_local import generate_segment_video, txt2img_generate, synthesize_project_video
from realtime import publish as ws_publish
import metrics  # 手册 §7.2 Prometheus 监控指标
from lora import task_runner as lora_runner  # LoRA 训练任务执行器（手册 §5.2）

logger = logging.getLogger("manju.worker")

POLL_INTERVAL = 3.0
STALE_RUNNING_SECS = 30 * 60  # 运行超过 30 分钟无进展 → 判定卡死（OPS-04 看门狗兜底）
MAX_AUTO_RETRY = 3            # M3 §4.1 失败自动重试硬上限（指数退避，超过则最终失败退冻结金）
AUTO_RETRY_BASE_DELAY = 30    # 第 n 次重试等待 30 * 2^n 秒
# CLOSE-05：单片段/合成生成的硬超时（KB 视频 600s）。与 30min 看门狗互为兜底：
# 看门狗防永久卡死，此处给单次调用明确上限，超时即按失败退避/退款。
VIDEO_TIMEOUT_SECS = int(os.environ.get("MANJU_VIDEO_TIMEOUT", "600"))
_watchdog_counter = 0
_watchdog_every = 10  # 每 10 次轮询执行一次看门狗扫描
_worker_thread = None
_stop_event = threading.Event()
_exec = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gen-exec")  # CLOSE-05 超时执行池
# 看门狗监督：worker 主循环线程若死亡则自动重建，避免队列永久冻结（本仓库曾因
# worker 线程静默退出导致 queued 任务冻结 18 分钟，只能靠人工重启后端）。
_supervisor_thread = None
_worker_last_beat = None          # worker 每轮循环刷新，用于检测阻塞
_SUPERVISOR_INTERVAL = 10.0       # 监督线程检查间隔（秒）
_WORKER_STALE_SECS = 30 * 60      # 心跳超过此值视为阻塞（仅告警，Python 无法杀线程）


def _trace(task):
    return (task or {}).get("trace_id") or "-"


def _emit(task, level, event, **kw):
    """LOG-01/03：关键位置输出含 trace_id 的结构化 JSON 日志，便于链路排查。"""
    rec = {"ts": int(time.time()), "level": level, "trace_id": _trace(task),
           "event": event, "task_id": (task or {}).get("task_id")}
    rec.update(kw)
    msg = json.dumps(rec, ensure_ascii=False)
    if level == "error":
        logger.error(msg)
    elif level == "warning":
        logger.warning(msg)
    else:
        logger.info(msg)


def _task_log(conn, task, level, message):
    """写库 + 实时推送该任务日志行（STR-01/02）。"""
    conn.execute(
        "INSERT INTO generation_logs (log_id, task_id, level, message, trace_id) VALUES (?,?,?,?,?)",
        (uid(), task["task_id"], level, message, _trace(task)))
    ws_publish("task:%s" % task["task_id"], "log", {"level": level, "message": message})


def _task_status(conn, task, status, progress=None, result_url=None, error_message=None):
    """更新任务状态并通过 WebSocket 实时推送 status_update（KB §18 通道 task:{id}）。"""
    sets, params = [], []
    if status:
        sets.append("status=?"); params.append(status)
    if progress is not None:
        sets.append("progress=?"); params.append(progress)
    if result_url:
        sets.append("result_url=?"); params.append(result_url)
        sets.append("thumbnail_url=?"); params.append(result_url)
    if error_message:
        sets.append("error_message=?"); params.append(error_message[:200])
    if status in ("succeeded", "failed", "cancelled"):
        sets.append("finished_at=?"); params.append(int(time.time()))
    if sets:
        conn.execute("UPDATE generation_tasks SET %s WHERE task_id=?" % ", ".join(sets),
                     params + [task["task_id"]])
    evt = {k: v for k, v in {"status": status, "progress": progress,
                             "result_url": result_url, "error_message": error_message}.items()
           if v is not None}
    evt["status"] = status or task.get("status")
    ws_publish("task:%s" % task["task_id"],
               "completed" if status == "succeeded" else ("failed" if status == "failed" else "status_update"),
               evt)


def _run_with_timeout(fn, *a, timeout=None, **kw):
    """CLOSE-05：在独立线程中执行生成调用并施加硬超时，超时即抛 RuntimeError（触发退避/退款）。

    timeout 缺省用 VIDEO_TIMEOUT_SECS；N04/N05 可按算力队列覆盖（高速 60s / 普通 120s，手册 §3.3.5）。
    """
    fut = _exec.submit(fn, *a, **kw)
    try:
        return fut.result(timeout=timeout or VIDEO_TIMEOUT_SECS)
    except FuturesTimeout:
        raise RuntimeError("生成调用超时（CLOSE-05，%ds）" % (timeout or VIDEO_TIMEOUT_SECS))


def _mark_failed(conn, task, note):
    """统一将任务置为 failed 并退还冻结金（闭环收尾）。"""
    try:
        refund(task["pre_auth_id"], reason=str(note)[:120], conn=conn)
    except Exception:
        pass
    conn.execute(
        """UPDATE generation_tasks SET status='failed', error_code='50001',
           error_message=?, finished_at=? WHERE task_id=?""",
        (str(note)[:200], int(time.time()), task["task_id"]))
    conn.execute("INSERT INTO generation_logs (log_id, task_id, level, message, trace_id) VALUES (?,?,?,?,?)",
                 (uid(), task["task_id"], "error", "生成失败：" + str(note)[:200], _trace(task)))
    _emit(task, "error", "task_failed", reason=str(note)[:200])
    # STR-01/02：实时推送失败
    ws_publish("task:%s" % task["task_id"], "failed", {"error_message": str(note)[:200]})
    seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (task["segment_id"],))
    if seg:
        conn.execute("UPDATE segments SET status='failed' WHERE segment_id=?", (task["segment_id"],))
    push_message(conn, "task", "片段生成失败", "原因：%s" % str(note)[:120], action_url="/tasks")


# ---------------------------------------------------------------------------
# P2 M3 运动检测回调（供 features.motion_qc.qc_and_retry 使用）
# 原 motion_qc 仅「断言」worker 提供这两个回调，但 worker 从未实现 →
# 品控的换 seed 重试 / 标记失败链路实际是断的。现补齐，使 P2 M3
# 「静态 PPT 禁静默通过」真正端到端生效（手册 M3 §4）。
# ---------------------------------------------------------------------------
def mark_video_task_failed(task, reason: str = "运动检测未通过", conn=None):
    """P2 M3：运动检测仍判定静态时，标记片段失败（退款 + 段状态 + 双通道通知）。
    供 features.motion_qc.qc_and_retry 的 mark_failed_fn 回调。

    可选传入 conn：worker 品控路径复用当前连接，避免 SQLite WAL 下嵌套连接写锁冲突。
    """
    _own = conn is None
    if _own:
        conn = get_conn()
    try:
        _mark_failed(conn, task, reason)
        if _own:
            conn.commit()
    finally:
        if _own:
            conn.close()


def _collect_asset_refs(conn, segment_id, shots=None):
    """取片段资产引用：优先 segment_asset_refs 表；为空时回退汇总 shots.asset_refs。

    编辑器（useProject.putShots）把资产绑在「分镜」上、只落到 shots.asset_refs，
    而 worker 生成时只读 segment_asset_refs —— 两条路径对不上，会导致
    「明明在界面里绑定了资产，生成的视频却和资产无关」（asset_refs 恒为空）。
    这里做兜底合并：任一路径落库都能取到资产，避免用户白绑。
    """
    refs = fetch_all(conn, "SELECT * FROM segment_asset_refs WHERE segment_id=?", (segment_id,))
    if refs:
        return refs
    if shots is None:
        shots = fetch_all(conn, 'SELECT * FROM shots WHERE segment_id=? ORDER BY "index" ASC',
                          (segment_id,))
    merged = []
    seen = set()
    for sh in (shots or []):
        raw = sh.get("asset_refs")
        if not raw:
            continue
        arr = raw
        if isinstance(raw, str):
            try:
                arr = json.loads(raw)
            except Exception:
                arr = []
        for r in (arr or []):
            if isinstance(r, dict):
                aid = r.get("asset_id")
            elif isinstance(r, str):
                aid = r
            else:
                aid = None
            if not aid or aid in seen:
                continue
            seen.add(aid)
            merged.append({
                "asset_id": aid,
                "asset_type": (r.get("asset_type") if isinstance(r, dict) else None) or "role",
                "stage_id": r.get("stage_id") if isinstance(r, dict) else None,
                "used_in": "shot",
            })
    if merged:
        logger.info(
            "[worker] segment_asset_refs 为空，回退从 shots.asset_refs 汇总 %d 条资产引用 (segment=%s)",
            len(merged), segment_id,
        )
    return merged


def regenerate_video_task(task, conn=None) -> str:
    """P2 M3：运动检测未通过时，换 seed 重新生成该片段视频，返回新视频文件路径。
    供 features.motion_qc.qc_and_retry 的 regenerate_fn 回调。
    qc_and_retry 已在调用前将 task['seed'] 扰动为本次重试 seed。

    可选传入 conn：worker 品控路径复用当前连接，避免 SQLite WAL 下嵌套连接写锁冲突。
    """
    _own = conn is None
    if _own:
        conn = get_conn()
    try:
        seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (task["segment_id"],))
        shots = fetch_all(conn, 'SELECT * FROM shots WHERE segment_id=? ORDER BY "index" ASC', (task["segment_id"],))
        asset_refs = _collect_asset_refs(conn, task["segment_id"], shots)
    finally:
        if _own:
            conn.close()
    if not seg:
        raise RuntimeError("regenerate_video_task: 找不到片段 %s" % task.get("segment_id"))
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "task_%s.mp4" % task["local_task_id"])
    gen_params = {
        "model_id": task.get("model_id") or "seedance-2.0-mini",
        "resolution": (seg or {}).get("resolution") or "720p",
        "seed": int(task.get("seed") if task.get("seed") is not None else -1),
    }
    level, note, tail_frame = _run_with_timeout(
        generate_segment_video,
        row_to_dict(seg), [row_to_dict(s) for s in shots], [row_to_dict(a) for a in asset_refs],
        out_path, gen_params)
    if level == "fail":
        raise RuntimeError(note)
    return out_path


# ======================================================================
# P4 M3 健壮性收尾（手册 §2 M3 / §4）
# 红线（§5）：重试硬上限真实生效 + retrying 持久化；失败推双通道（不静默）；
#   显存释放优雅 free memory（不杀进程）；不破坏 P0-P3 派发路径。
# ======================================================================

def handle_retry(conn, task, error, is_image=False):
    """M3 §4.1 重试状态机（输入→处理→输出）。

    输入：失败任务 + 异常
    处理：
      1) 递增 retry_count 并持久化 status='retrying'（修复原 bug：写回 'queued'）；
      2) 判断硬上限 MAX_AUTO_RETRY=3：超过 → 最终 failed + 退款；
      3) 未超限 → 退避 30*2^n 秒 + seed 扰动后写回 next_attempt_at 等待派发。
    输出：'retrying' 或 'failed'。

    错误分类（禁止静默报错 / 报错即停）：
      - 确定性错误（工作流节点执行错误、模型/Vae/Checkpoint 权重不存在等）重试无意义，
        且会违反「报错同时直接停止生成」：这类错误一律跳过重试，直接标记 failed 并透传原因。
      - 瞬时错误（ComfyUI 未启动、连接拒绝、执行超时）才允许有限次退避重试。
    """
    rc = task.get("retry_count") or 0
    table = "image_tasks" if is_image else "generation_tasks"
    # 确定性错误：不重试，立即失败并透传（报错即停）。
    # 2026-08-31 增加在线调用分支（REDUN-02：4xx 不重试）——此前在线 404 也走
    # 30*2^n 退避，一次注定失败的任务要 5~6 分钟才反馈，用户体感「点了半天没反应」。
    if _is_fatal_comfy_error(error) or _is_fatal_online_error(error):
        if is_image:
            _mark_image_failed(conn, task, error)
        else:
            _mark_failed(conn, task, error)
            notify_failure(task)
        conn.commit()
        logger.warning("[handle_retry] fatal error → skip retry, task=%s err=%s",
                       task.get("task_id"), str(error)[:200])
        return "failed"
    if rc < MAX_AUTO_RETRY:
        backoff = AUTO_RETRY_BASE_DELAY * (2 ** rc)
        # seed 扰动（避免批量任务同时重试造成惊群）
        jitter = random.randint(0, 15)
        delay = backoff + jitter
        next_at = int(time.time()) + delay
        conn.execute(
            "UPDATE %s SET status='retrying', retry_count=?, next_attempt_at=? WHERE task_id=?" % table,
            (rc + 1, next_at, task["task_id"]))
        if is_image:
            conn.execute("UPDATE image_tasks SET error_message=? WHERE task_id=?",
                         (str(error)[:200], task["task_id"]))
            # 关键：把「正在重试 + 原因」实时透传到前台，禁止静默重试
            ws_publish("task:%s" % task["task_id"], "status_update",
                       {"status": "retrying", "progress": 0,
                        "error_message": "生成出错，%ds 后自动重试（第 %d/%d 次）：%s" % (
                            delay, rc + 1, MAX_AUTO_RETRY, str(error)[:160])})
        else:
            # image_tasks 与 generation_tasks 解耦：generation_logs 有
            # REFERENCES generation_tasks(task_id) 外键，文生图 task_id 不在其中，
            # 写 generation_logs 会触发 FOREIGN KEY constraint failed。
            _task_log(conn, task, "warning",
                      "%s失败，%ds 后自动重试（第 %d/%d 次）：%s" % (
                          "生成", delay, rc + 1, MAX_AUTO_RETRY, str(error)[:120]))
        ws_publish("task:%s" % task["task_id"], "status_update", {"status": "retrying", "progress": 0})
        _emit(task, "warning", "task_retry", backoff=delay, attempt=rc + 1,
              error=str(error)[:120], kind="image" if is_image else "video")
        conn.commit()
        return "retrying"
    # 超过硬上限：最终失败 + 退款（CLOSE-04）+ 双通道通知
    if is_image:
        _mark_image_failed(conn, task, error)
    else:
        _mark_failed(conn, task, error)
        notify_failure(task)
    conn.commit()
    return "failed"


# REDUN-02：4xx 属永久性错误，重试无意义。
# 背景（2026-08-31 实测）：在线视频提交 lite-i2v-250428 返回 404，worker 仍按
# 30*2^n 退避重试 3 次（68s / 125s / …），叠加每次 ~30s 的 prompt+参考图构建，
# 一次注定失败的任务要 5~6 分钟才把 failed 反馈给用户 —— 用户体感就是「点了半天没反应」。
# 故 4xx（含方舟业务错误码）一律跳过重试，立即 failed 并透传原因，失败反馈降至秒级。
# 例外：429（限流）仍保留重试——退避后很可能成功；5xx / 超时 / 连接错误属瞬时，照常重试。
_ONLINE_FATAL_RE = re.compile(
    r"HTTP 40[0-9]\b"               # 400~409（含 404/400/401/403/402）；
                                    # 注意 429 是「42」开头，不会被 40[0-9] 命中，
                                    # 且 429 已在下方瞬时白名单，双保险保留重试
    r"|InvalidEndpointOrModel"      # 方舟：模型或 endpoint 不存在 / 无权限
    r"|ModelNotOpen"                # 方舟：模型未开通
    r"|SetLimitExceeded"            # 方舟：账号额度已达上限（重试不会恢复）
    r"|AuthenticationError"         # 鉴权失败
    r"|PermissionDenied"
    r"|InvalidParameter"
    r"|MissingParameter"
    r"|does not exist or you do not have access"
)
# 瞬时错误白名单：命中则**不**判 fatal，仍允许退避重试（优先级高于上面的 fatal 正则）
_ONLINE_TRANSIENT_RE = re.compile(
    r"HTTP 429\b"                   # 限流：退避后可恢复
    r"|HTTP 50[0-9]\b"              # 服务端错误
    r"|超时|timeout|Timeout"
    r"|拒绝连接|WinError|ConnectionError"
    r"|未启动"
)


def _is_fatal_online_error(error):
    """判定在线（方舟/火山等）调用错误是否为「确定性错误」（重试无意义，应立即失败）。

    输入：异常或错误字符串
    处理：先命中瞬时白名单 → 可重试；再命中 4xx/业务错误码 → 不可重试
    输出：True=立即 failed（跳过重试）；False=允许退避重试
    """
    s = str(error or "")
    if not s:
        return False
    if _ONLINE_TRANSIENT_RE.search(s):
        return False
    return bool(_ONLINE_FATAL_RE.search(s))


def _is_fatal_comfy_error(error):
    """判定 ComfyUI 错误是否为「确定性错误」（重试无意义、应立即停止生成）。

    命中以下任一模式视为致命，跳过自动重试直接失败：
      - 工作流节点执行错误（如 VAE 通道不匹配、张量形状不符、缺输入）；
      - 模型 / Vae / Checkpoint / LoRA / UNet / CLIP 权重不存在；
      - 工作流校验失败（节点缺少必需输入）。
    瞬时错误（ComfyUI 未启动 / 连接拒绝 / 超时 / 未产出图像）不命中，仍可退避重试。
    """
    s = str(error or "")
    fatal_markers = (
        "ComfyUI 执行错误",
        "ComfyUI 进程无响应",
        "权重 不存在",
        "模型不存在",
        "checkpoint",
        "vae_name",
        "unet_name",
        "clip_name",
        "Required input is missing",
        "prompt_outputs_failed_validation",
        "缺少必需输入",
        "校验失败",
        "未配置 ComfyUI",
        "安装根目录",
    )
    transient_markers = (
        "未启动",
        "拒绝连接",
        "WinError",
        "轮询超时",
        "执行完成但未产出图像文件",
        "生成调用超时",
    )
    if any(m in s for m in transient_markers):
        return False
    return any(m in s for m in fatal_markers)


def notify_failure(task):
    """M3 §4.2 失败提示双通道（输入→处理→输出）。

    输入：failed 任务（需含 task_id / local_task_id / error_message）
    处理：
      1) video:{local_task_id} 频道推 failed 事件（原 bug：声明但无 publish）；
      2) task:{task_id} 频道也推（双通道，前端订阅任一即可见）。
    输出：前端可见的失败提示（含原因）。
    """
    reason = (task.get("error_message") or "生成失败")[:200]
    gen_id = task.get("local_task_id") or task.get("task_id")
    if gen_id:
        ws_publish("video:%s" % gen_id, "failed",
                   {"event": "failed", "task_id": task.get("task_id"), "reason": reason})
    ws_publish("task:%s" % task["task_id"], "failed",
               {"event": "failed", "reason": reason})


def release_vram_if_idle():
    """M3 §4.3 空闲优雅释放显存（输入→处理→输出）。

    输入：worker 空闲状态（无运行任务）
    处理：
      1) 查运行中任务数（生成/文生图/LoRA 任一在跑 → busy，不释放避免打断）；
      2) 空闲 → 调 ComfyUI free memory（POST /free，优雅卸载，不杀进程）；
         Ollama 本地推理若占显存，best-effort 释放（无可靠 stop API 则诚实跳过，不假装）。
    输出：'busy'（有运行任务）或 'released'（已释放）。
    """
    conn = get_conn()
    try:
        running = fetch_one(conn,
            "SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status='running')"
            " + (SELECT COUNT(*) FROM image_tasks WHERE status='running')"
            " + (SELECT COUNT(*) FROM lora_train_tasks WHERE status='running') AS c")
        if (running or {}).get("c", 0):
            return "busy"
    finally:
        conn.close()
    # 优雅释放 ComfyUI 显存（不杀进程）
    try:
        from layer0.comfyui_service import get_service
        svc = get_service()
        if svc.ping():
            svc.free_memory()   # POST /free {"unload_models": true}
    except Exception as e:
        _emit(None, "warning", "vram_release_comfy_skip", error=str(e)[:120])
    return "released"


def select_submission_strategy(task):
    """提交策略选择（纯函数，可单测）：
    - 引擎 engine='online'（在线视频模型）→ runninghub（进 generate_segment_video 的在线分流）；
    - workflow_json 非空 → local_comfy（本地 ComfyUI 提交）；
    - 否则 → runninghub（既有路径）。
    engine 存于 task.params（JSON），不在顶层列。
    """
    if task.get("workflow_json"):
        try:
            _tp = json.loads(task.get("params") or "{}") if task.get("params") else {}
            if _tp.get("engine") == "online":
                return "runninghub"
        except Exception:
            pass
        return "local_comfy"
    return "runninghub"


def _serve_local_workflow(task):
    """本地 ComfyUI 提交分支（M2 §6）：消费翻译后的 workflow_json 提交到 ComfyUI /prompt。
    isolation_level=None：长耗时生成期间 _task_log 等增量写立即提交，避免未提交事务长期持有写锁引发 database is locked 级联。

    仅当 generation_tasks.workflow_json 非空时由 _serve_one 调度；现有 RunningHub 任务
    workflow_json 为 NULL，不受影响（非破坏性）。结果写入 result_url + 段状态；
    失败抛错由 _serve_one 统一 CLOSE-03 重试/退款。ComfyUI 未启动 → svc.generate 诚实抛错。
    """
    import json as _json
    from layer0 import comfyui_service

    conn = get_conn()
    conn.isolation_level = None  # 自动提交：长耗时生成期间 _task_log 增量写立即落库，避免未提交事务长期持有写锁
    try:
        conn.execute(
            "UPDATE generation_tasks SET status='running', started_at=?, progress=0 WHERE task_id=?",
            (int(time.time()), task["task_id"]))
        conn.commit()
        ws_publish("task:%s" % task["task_id"], "status_update", {"status": "processing", "progress": 0})

        try:
            wf = _json.loads(task["workflow_json"])
        except Exception as e:
            raise RuntimeError("workflow_json 解析失败: %s" % e)

        svc = comfyui_service.get_service()
        out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
        # 本地 ComfyUI 出片期间采样硬件能耗（失败不影响任务）
        _eng = _energy_start("workflow")
        try:
            local = svc.generate(wf, out_dir, timeout=VIDEO_TIMEOUT_SECS)
        finally:
            _energy_done(conn, task["task_id"], "workflow", _eng)

        # ---- P2 M3 运动检测品控（本地 ComfyUI 分支，手册 M3 §4） ----
        try:
            from features.motion_qc import qc_and_retry as _qc_and_retry
            _qc_task = dict(task)
            _qc_task["video_path"] = local
            _qc_task["seed"] = task.get("seed")
            _qc_res = _qc_and_retry(
                {"segment_id": task["segment_id"]},
                _qc_task,
                regenerate_fn=lambda t: regenerate_video_task(t, conn=conn),
                mark_failed_fn=lambda t, reason="运动检测未通过": mark_video_task_failed(t, reason, conn=conn),
                max_retry=2,
            )
            if _qc_res.get("is_static"):
                if _qc_res.get("note") in ("frame_extract_failed", "too_few_frames"):
                    logger.warning("motion_qc(local_comfy) 取证失败(%s)，放行不标记失败", _qc_res.get("note"))
                else:
                    logger.warning("local_comfy segment %s 运动检测未通过（静态），已标记失败", task["task_id"])
                    return
        except Exception as _qc_err:
            logger.error("motion_qc(local_comfy) 异常（降级放行）：%s", _qc_err)
        # ---- P2 M3 结束 ----

        # 成功：实扣积分（翻转冻结）+ 写结果
        cost = task.get("cost_credits") or 0
        try:
            settle(task["pre_auth_id"], conn=conn)
        except ApiError:
            pass
        rel_url = "/file?name=" + os.path.basename(local)
        seg = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?", (task["segment_id"],))
        if seg:
            conn.execute(
                "UPDATE segments SET status='succeeded', video_url=?, thumbnail_url=? WHERE segment_id=?",
                (rel_url, rel_url, task["segment_id"]))
        _task_status(conn, task, "succeeded", progress=100, result_url=rel_url)
        _task_log(conn, task, "info", "本地 ComfyUI 生成完成")
        push_message(conn, "task", "片段生成完成",
                     "片段《%s》已本地生成" % ((seg or {}).get("title", "")),
                     action_url="/projects/%s/production" % ((seg or {}).get("project_id") or ""))
        ws_publish("credits", "balance_update", {"task_id": task["task_id"], "cost": cost})
        log_operation(conn, "segment_generate_local", "segment", task["segment_id"], cost_credits=cost)
        _emit(task, "info", "task_succeeded", cost_credits=cost, note="local_comfy")
        conn.commit()
    finally:
        conn.close()


def _serve_one(task):
    if task.get("model_id") == "synthesize":
        return _serve_synthesize(task)
    if select_submission_strategy(task) == "local_comfy":
        return _serve_local_workflow(task)
    conn = get_conn()
    conn.isolation_level = None  # 自动提交：长耗时生成期间 _task_log 增量写立即落库，避免未提交事务长期持有写锁
    try:
        conn.execute("UPDATE generation_tasks SET status='running', started_at=?, progress=0 WHERE task_id=?",
                     (int(time.time()), task["task_id"]))
        conn.commit()
        # STR-01/02：实时推送「进入推理」状态
        ws_publish("task:%s" % task["task_id"], "status_update", {"status": "processing", "progress": 0})

        # §4.2 步骤级进度发射器：贯穿本任务的步骤列表/真实进度/模型/日志
        from progress import ProgressEmitter
        _emitter = ProgressEmitter(
            task["task_id"], trace_id=task.get("trace_id"),
            steps=["组装 workflow", "提交 ComfyUI", "生成中", "品控"],
            model=(task.get("model_id") or "ComfyUI"),
            on_log=lambda level, msg: _task_log(conn, task, level, msg))
        _emitter.start()

        segment = fetch_one(conn, "SELECT * FROM segments WHERE segment_id=?",
                            (task["segment_id"],))
        shots = fetch_all(conn, 'SELECT * FROM shots WHERE segment_id=? ORDER BY "index" ASC',
                          (task["segment_id"],))
        asset_refs = _collect_asset_refs(conn, task["segment_id"], shots)

        out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "task_%s.mp4" % task["local_task_id"])

        gen_params = {
            "model_id": task.get("model_id") or "seedance-2.0-mini",
            "resolution": (segment or {}).get("resolution") or "720p",

            "seed": int(task.get("seed") if task.get("seed") is not None
                       else (segment or {}).get("seed", -1) or -1),
        }
        # 透传 Director 入队时附加的镜头参数（first_frame/enable_tail_frame/priority_level 等）；
        # 当前引擎仅消费 resolution/seed，其余为 full 版兼容预留（不破坏既有 dispatch 路径）。
        gen_timeout = None
        try:
            _tp = json.loads(task.get("params") or "{}") if task.get("params") else {}
        except Exception:
            _tp = {}
        # duration / ratio / audio 是在线视频引擎真实消费的参数
        # （见 online_video_gen.generate_segment_video_online → _build_volcano_payload）。
        # 此前未透传，导致前端选的时长与「生成音频」被丢弃，恒以默认 5s + 无音频提交。
        for _k in ("engine", "first_frame", "enable_tail_frame", "priority_level",
                   "asset_inject_config", "global_style_ref",
                   "duration", "ratio", "audio"):
            if _k in _tp and _tp[_k] is not None:
                gen_params[_k] = _tp[_k]
        # N04/N05 算力队列超时（手册 §3.3.5）：高速队列 60s / 普通队列 120s
        if isinstance(_tp.get("gen_timeout"), (int, float)) and _tp["gen_timeout"] > 0:
            gen_timeout = int(_tp["gen_timeout"])
        level, note, tail_frame = _run_with_timeout(
            generate_segment_video,
            row_to_dict(segment) if segment else {"segment_id": task["segment_id"]},
            [row_to_dict(s) for s in shots],
            [row_to_dict(a) for a in asset_refs],
            out_path,
            gen_params,
            _emitter,
            timeout=gen_timeout,
        )

        if level == "fail":
            if _emitter is not None:
                _emitter.fail(note)
            try:
                from director.review_engine import publish_review_if_risk
                publish_review_if_risk((segment or {}).get("project_id"), "P4",
                                       {"failed": True, "reason": note}, operation="segment_generate")
            except Exception:
                pass
            raise RuntimeError(note)

        # ---- P2 M3 运动检测品控（静态 PPT 禁静默通过，手册 M3 §4） ----
        try:
            if _emitter is not None:
                _emitter.step(3, "品控")
            from features.motion_qc import qc_and_retry as _qc_and_retry
            _qc_task = dict(task)
            _qc_task["video_path"] = out_path
            _qc_task["seed"] = gen_params.get("seed", _qc_task.get("seed"))
            _qc_res = _qc_and_retry(
                segment if segment is not None else {"segment_id": task["segment_id"]},
                _qc_task,
                regenerate_fn=lambda t: regenerate_video_task(t, conn=conn),
                mark_failed_fn=lambda t, reason="运动检测未通过": mark_video_task_failed(t, reason, conn=conn),
                max_retry=2,
            )
            if _qc_res.get("is_static"):
                # 取证失败（ffmpeg 缺/帧不足）属基础设施问题：不放行失败、亦不静默吞，记录后放行
                if _qc_res.get("note") in ("frame_extract_failed", "too_few_frames"):
                    logger.warning("motion_qc 取证失败(%s)，放行不标记失败", _qc_res.get("note"))
                else:
                    # 真·静态：qc_and_retry 已内部换 seed 重试 ≤2 仍静态 → mark_video_task_failed
                    # 已退款 + 标记段/任务失败；此处提前返回，避免下方误标 succeeded
                    logger.warning("segment %s 运动检测未通过（静态），已标记失败", task["task_id"])
                    if _emitter is not None:
                        _emitter.fail("运动检测未通过（静态画面）")
                    try:
                        from director.review_engine import publish_review_if_risk
                        publish_review_if_risk((segment or {}).get("project_id"), "P4",
                                               {"failed": False, "qc_passed": False, "retry_count": 2},
                                               operation="motion_qc")
                    except Exception:
                        pass
                    return
        except Exception as _qc_err:
            # 品控异常不得阻塞主生成链路（降级放行，但记录不静默吞）
            logger.error("motion_qc 异常（降级放行）：%s", _qc_err)
        # ---- P2 M3 结束 ----

        # 成功：实扣积分（翻转冻结状态）+ 写结果
        cost = task.get("cost_credits") or 0
        try:
            settle(task["pre_auth_id"], conn=conn)
        except ApiError:
            pass
        rel_url = "/file?name=task_%s.mp4" % task["local_task_id"]
        if segment:
            conn.execute("UPDATE segments SET status='succeeded', video_url=?, thumbnail_url=? WHERE segment_id=?",
                         (rel_url, rel_url, task["segment_id"]))
        # N04/N05：尾帧路径落库，供同场景下一分镜作首帧参考（首尾帧锚定）
        if tail_frame:
            try:
                conn.execute("UPDATE generation_tasks SET last_frame_path=? WHERE task_id=?",
                             (tail_frame, task["task_id"]))
            except Exception:
                pass
        # DB 落地 + WebSocket 实时推送 completed（STR-01/02）
        _task_status(conn, task, "succeeded", progress=100, result_url=rel_url)
        if _emitter is not None:
            _emitter.done(result=rel_url)
        _task_log(conn, task, "info", "生成完成：" + note)
        push_message(conn, "task", "片段生成完成",
                     "片段《%s》已生成（%s）" % ((segment or {}).get("title", ""), note),
                     action_url="/projects/%s/production" % ((segment or {}).get("project_id") or ""))
        ws_publish("credits", "balance_update", {"task_id": task["task_id"], "cost": cost})
        log_operation(conn, "segment_generate", "segment", task["segment_id"],
                      cost_credits=cost)
        _emit(task, "info", "task_succeeded", cost_credits=cost, note=note)
        conn.commit()
    except Exception as e:
        # 失败：按 M3 §4.1 重试状态机处理（持久化 retrying + 硬上限 + 双通道通知）
        handle_retry(conn, task, e)
    finally:
        conn.close()


def _serve_synthesize(task):
    """Phase 5（合成全集）：把项目下所有已生成成功的片段视频拼接为一个 MP4。

    与 _serve_one 对称：pre-auth 结算、写结果、失败退款/重试（CLOSE-01/03/04）。
    isolation_level=None：合成期间增量写立即提交，避免长事务持有写锁。
    """
    conn = get_conn()
    conn.isolation_level = None  # 自动提交：合成期间 _task_log 等增量写立即落库，避免未提交事务长期持有写锁
    try:
        conn.execute("UPDATE generation_tasks SET status='running', started_at=?, progress=0 WHERE task_id=?",
                     (int(time.time()), task["task_id"]))
        conn.commit()
        # STR-01/02：实时推送「进入推理」状态
        ws_publish("task:%s" % task["task_id"], "status_update", {"status": "processing", "progress": 0})

        # §4.2 / §9 步骤级进度：步骤列表须与实际执行的后期严格一致，杜绝假进度（红线）。
        # 合成参数须先于发射器创建解析，才能据其构造「仅含真实会执行步骤」的动态列表。
        try:
            synth_options = json.loads(task.get("params") or "{}") if task.get("params") else {}
        except Exception:
            synth_options = {}
        synth_options.setdefault("mode", "video_only")
        synth_options.setdefault("audio", False)
        synth_options.setdefault("subtitle", False)

        from progress import ProgressEmitter
        from ai_local import build_synth_steps
        _emitter = ProgressEmitter(
            task["task_id"], trace_id=task.get("trace_id"),
            steps=build_synth_steps(synth_options),
            model="ffmpeg",
            on_log=lambda level, msg: _task_log(conn, task, level, msg))
        _emitter.start()

        seg = fetch_one(conn, "SELECT project_id FROM segments WHERE segment_id=?",
                        (task["segment_id"],))
        project_id = seg["project_id"] if seg else None
        if not project_id:
            raise RuntimeError("无法定位合成全集所属项目")

        out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "synth_%s.mp4" % project_id)

        # 成片合成偏 CPU/IO，同样计入本地资源消耗
        _eng = _energy_start("synthesis")
        try:
            level, note = _run_with_timeout(synthesize_project_video, project_id, out_path, synth_options, _emitter)
        finally:
            _energy_done(conn, task["task_id"], "synthesis", _eng)
        if level == "fail":
            if _emitter is not None:
                _emitter.fail(note)
            raise RuntimeError(note)

        # §6 P5 导演监督：合成缺音频/时长异常（命中才推 director.review，无风险静默）
        try:
            from director.review_engine import publish_review_if_risk
            from ai_local import _has_audio
            _want_audio = bool(synth_options.get("audio"))
            _has_audio_now = _has_audio(out_path) if os.path.exists(out_path) else False
            _p5_payload = {"tts_failed": False, "has_audio": (not _want_audio) or _has_audio_now}
            publish_review_if_risk(project_id, "P5", _p5_payload, operation="project_synthesize")
        except Exception:
            pass

        cost = task.get("cost_credits") or 0
        try:
            settle(task["pre_auth_id"], conn=conn)
        except ApiError:
            pass
        rel_url = "/file?name=synth_%s.mp4" % project_id
        # 合成缩略图：从成片抽首帧 jpg，供前端 <img> 预览（不再把视频文件当缩略图）。
        # 抽帧失败则降级回退用成片 URL（前端 <video preload=metadata> 仍可显示首帧）。
        thumb_rel = "/file?name=synth_%s.jpg" % project_id
        thumb_path = os.path.join(out_dir, "synth_%s.jpg" % project_id)
        thumb_db = rel_url
        try:
            try:
                from ai_local import FFMPEG_BIN as _ffbin
            except Exception:
                _ffbin = "ffmpeg"
            import subprocess as _sp
            _sp.run([_ffbin, "-y", "-ss", "1", "-i", out_path, "-vframes", "1", thumb_path],
                    stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, timeout=30)
            thumb_db = thumb_rel if os.path.exists(thumb_path) else rel_url
        except Exception:
            thumb_db = rel_url
        conn.execute(
            """UPDATE generation_tasks SET status='succeeded', result_url=?, thumbnail_url=?,
               cost_credits=?, finished_at=?, params=? WHERE task_id=?""",
            (rel_url, thumb_db, cost, int(time.time()),
             json.dumps(synth_options, ensure_ascii=False), task["task_id"]))
        if _emitter is not None:
            _emitter.done(result=rel_url)
        _task_log(conn, task, "info", "合成全集完成：" + note)
        push_message(conn, "task", "合成全集完成",
                     "项目《%s》已合成为完整视频" % (project_id,), action_url="/projects/%s/production" % (project_id or ""))
        ws_publish("task:%s" % task["task_id"], "completed",
                   {"status": "succeeded", "progress": 100, "result_url": rel_url})
        ws_publish("credits", "balance_update", {"task_id": task["task_id"], "cost": cost})
        log_operation(conn, "project_synthesize", "project", project_id, cost_credits=cost)
        _emit(task, "info", "synthesize_succeeded", cost_credits=cost, note=note)
        conn.commit()
    except Exception as e:
        # 失败：按 M3 §4.1 重试状态机处理（持久化 retrying + 硬上限 + 双通道通知）
        handle_retry(conn, task, e)
    finally:
        conn.close()


def _last_active_at(row):
    """取任务「最近活跃时间」= max(started_at, progress_detail.updated_at)。

    看门狗据此判断卡死：只盯 started_at 会在重负载任务（视频超分/放大单次 30~40 分钟）
    运行到第 30 分钟时被误杀——即便节点进度每几秒都在更新。故以「最近一次进度
    上报时间」为准，有真实进度推进的任务不会被回收。
    """
    started = row.get("started_at") if isinstance(row, dict) else getattr(row, "started_at", None)
    last = started or 0
    pd = row.get("progress_detail") if isinstance(row, dict) else getattr(row, "progress_detail", None)
    if pd:
        try:
            upd = json.loads(pd).get("updated_at")
            if upd and upd > last:
                last = upd
        except Exception:
            pass
    return last


def _watchdog(conn):
    """CLOSE-01：将卡死的 running 任务判定 failed。"""
    cutoff = int(time.time()) - STALE_RUNNING_SECS
    stuck = fetch_all(conn,
        "SELECT * FROM generation_tasks WHERE status='running' AND started_at IS NOT NULL",
        ())
    killed = []
    for t in stuck:
        row = row_to_dict(t)
        if _last_active_at(row) < cutoff:
            try:
                _mark_failed(conn, row, "任务运行超时（>%d 分钟无进展）被看门狗回收" % (STALE_RUNNING_SECS // 60))
                killed.append(t["task_id"] if isinstance(t, dict) else t["task_id"])
            except Exception:
                pass
    if killed:
        conn.commit()


def _watchdog_images(conn):
    """CLOSE-01：文生图任务同样需要卡死回收。"""
    cutoff = int(time.time()) - STALE_RUNNING_SECS
    stuck = fetch_all(conn,
        "SELECT * FROM image_tasks WHERE status='running' AND started_at IS NOT NULL",
        ())
    killed = []
    for t in stuck:
        row = dict(t) if not isinstance(t, dict) else t
        if _last_active_at(row) < cutoff:
            try:
                conn.execute("UPDATE image_tasks SET status='failed', error_message=? WHERE task_id=?",
                             ("任务运行超时（>%d 分钟无进展）被看门狗回收" % (STALE_RUNNING_SECS // 60), row["task_id"]))
                killed.append(row["task_id"])
            except Exception:
                pass
    if killed:
        conn.commit()


def _mark_image_failed(conn, task, note):
    """文生图任务失败收尾（无积分冻结，仅记录并通知）。"""
    try:
        conn.execute(
            """UPDATE image_tasks SET status='failed', error_message=?, finished_at=? WHERE task_id=?""",
            (str(note)[:200], int(time.time()), task["task_id"]))
        push_message(conn, "task", "文生图失败", "原因：%s" % str(note)[:120], action_url="/text-to-image")
        ws_publish("task:%s" % task["task_id"], "failed", {"error_message": str(note)[:200]})
        conn.commit()
    except Exception:
        pass


class _CancelledByUser(Exception):
    """用户手动取消任务时抛出，用于中止 txt2img_generate 循环。"""
    pass


# ======================================================================
# 本地任务能耗采样（2026-09-15）：
#   包裹本地重活调用（ComfyUI 出图/出片/合成），执行期间逐次采样 CPU/内存/显卡功率，
#   积分成电量（Wh）后落 resource_task_energy，供首页「本地资源消耗」统计。
#   能耗统计属旁路：任何失败只打 warning，绝不影响任务状态机（CLOSE-02 不静默吞，但要分级）。
# ======================================================================
def _energy_start(kind):
    try:
        from resource_energy import EnergySampler
        return EnergySampler(kind).start()
    except Exception as e:
        logger.warning("能耗采样器启动失败（跳过能耗统计）: %s", e)
        return None


def _energy_done(conn, task_id, kind, sampler):
    if sampler is None:
        return
    try:
        from resource_energy import record_task_energy
        record_task_energy(conn, task_id, kind, sampler.stop())
    except Exception as e:
        logger.warning("能耗记录失败（不影响任务）: task=%s err=%s", task_id, e)


def _serve_image_one(task):
    """文生图任务执行：调用 ai_local.txt2img_generate，逐张增量回写进度。
    isolation_level=None：出图期间增量写立即提交，避免长事务持有写锁。
    """
    conn = get_conn()
    conn.isolation_level = None  # 自动提交：出图期间 _task_log 等增量写立即落库，避免未提交事务长期持有写锁
    try:
        # 取消检查 1：开始前检查是否已被用户取消
        cur_status = (task.get("status") or "").strip()
        if cur_status == "cancelled":
            logger.info("t2i task already cancelled, skip: %s", task["task_id"])
            return

        conn.execute("UPDATE image_tasks SET status='running', started_at=? WHERE task_id=?",
                     (int(time.time()), task["task_id"]))
        conn.commit()

        params = {}
        try:
            params = json.loads(task.get("params") or "{}")
        except Exception:
            pass

        width = int(params.get("width") or 1024)
        height = int(params.get("height") or 576)
        steps = int(params.get("steps") or 20)
        cfg = float(params.get("cfg") or 7.0)
        count = int(params.get("count") or 4)
        seed = int(params.get("seed") or -1)
        enhance = bool(params.get("enhance", True))
        orchestrator = params.get("orchestrator") or "ollama"
        style = params.get("style") or "写实"
        task_id = task["task_id"]

        def on_progress(done, total, img):
            c2 = get_conn()
            try:
                # 取消检查 2：每张图完成后检查是否已被用户取消
                row = fetch_one(c2, "SELECT status, result FROM image_tasks WHERE task_id=?", (task_id,))
                if row and (row.get("status") or "") == "cancelled":
                    raise _CancelledByUser()
                prev = []
                if row and row.get("result"):
                    try:
                        prev = json.loads(row["result"]).get("images") or []
                    except Exception:
                        prev = []
                prev.append(img)
                result = json.dumps({"images": prev, "progress": done, "total": total},
                                    ensure_ascii=False)
                c2.execute("UPDATE image_tasks SET result=?, progress=? WHERE task_id=?",
                           (result, done, task_id))
                c2.commit()
                ws_publish("task:%s" % task_id, "progress", {"progress": done, "total": total})
            finally:
                c2.close()

        def on_stage(stage_info):
            """阶段级实时进度（资源检查/节点/模型/显存/耗时），写入 progress_detail 供前台详细展示。"""
            c3 = get_conn()
            try:
                detail = dict(stage_info)
                detail["updated_at"] = int(time.time())
                c3.execute("UPDATE image_tasks SET progress_detail=? WHERE task_id=?",
                           (json.dumps(detail, ensure_ascii=False), task_id))
                c3.commit()
                ws_publish("task:%s" % task_id, "stage", detail)
            except Exception:
                pass
            finally:
                c3.close()

        # 本地 ComfyUI 出图期间采样硬件能耗（本机 CPU/内存/显卡），用于首页本地资源消耗
        _eng = _energy_start("image")
        try:
            out = txt2img_generate(
                task["prompt"], task.get("negative_prompt") or "", width, height,
                steps, cfg, count, seed, enhance, orchestrator, style, on_progress=on_progress,
                template=params.get("template"), polish=params.get("polish"),
                res_selector=params.get("res_selector"), on_stage=on_stage)
        finally:
            _energy_done(conn, task["task_id"], "image", _eng)

        # 取消检查 3：生成完成后、写 succeeded 前再检查一次
        chk = fetch_one(conn, "SELECT status FROM image_tasks WHERE task_id=?", (task_id,))
        if chk and (chk.get("status") or "") == "cancelled":
            logger.info("t2i task cancelled during generation, skip success: %s", task_id)
            return

        result = json.dumps({
            "images": out["images"],
            "prompt_used": out["prompt_used"],
            "negative_used": out["negative_used"],
            "orchestrator_used": out["orchestrator_used"],
            "model": out["model"],
            "template": out.get("template"),
            # 实际生效的采样参数 + 耗时（预览弹窗/历史详情展示完整生成参数用；
            # 自定义工作流会覆盖前端默认值，故一律以 txt2img_generate 的最终值为准）
            "sampler": out.get("sampler"),
            "scheduler": out.get("scheduler"),
            "steps": out.get("steps", steps),
            "cfg": out.get("cfg", cfg),
            "width": out.get("width", width),
            "height": out.get("height", height),
            "elapsed_ms": out.get("elapsed_ms"),
            "note": out["note"],
        }, ensure_ascii=False)
        conn.execute(
            """UPDATE image_tasks SET status='succeeded', result=?, progress=?, error_message=?, finished_at=?
               WHERE task_id=?""",
            (result, len(out["images"]), "", int(time.time()), task_id))
        push_message(conn, "task", "文生图完成",
                     "已生成 %d 张图像（%s）" % (len(out["images"]), out.get("orchestrator_used") or "原始提示词"),
                     action_url="/text-to-image")
        ws_publish("task:%s" % task_id, "completed", {"status": "succeeded", "progress": len(out["images"])})
        log_operation(conn, "t2i_generate", "image_task", task_id, cost_credits=0)
        conn.commit()
    except _CancelledByUser:
        logger.info("t2i task cancelled in on_progress: %s", task["task_id"])
        # 不重试，保持 cancelled 状态
        try:
            conn.execute(
                "UPDATE image_tasks SET status='cancelled', error_message='用户手动取消', finished_at=? WHERE task_id=?",
                (int(time.time()), task["task_id"]))
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        # CLOSE-03：失败自动退避重试；超过上限才最终失败
        # 但如果是已取消的任务，不重试
        chk2 = fetch_one(conn, "SELECT status FROM image_tasks WHERE task_id=?", (task.get("task_id"),))
        if chk2 and (chk2.get("status") or "") == "cancelled":
            logger.info("t2i task was cancelled, skip retry: %s", task["task_id"])
            return
        # 失败：按 M3 §4.1 重试状态机处理（持久化 retrying + 硬上限 + 退款）
        handle_retry(conn, task, e, is_image=True)
    finally:
        conn.close()


def _loop():
    global _watchdog_counter, _worker_last_beat
    while not _stop_event.is_set():
        _worker_last_beat = time.time()
        try:
            conn = get_conn()
            try:
                _watchdog_counter += 1
                if _watchdog_counter >= _watchdog_every:
                    _watchdog_counter = 0
                    _watchdog(conn)
                    _watchdog_images(conn)
                # LoRA 训练显存互斥：训练 running 时，暂停并发生成/文生图派发（手册 §5.2 / §11.2）
                lora_running = fetch_one(conn,
                    "SELECT 1 FROM lora_train_tasks WHERE status='running' LIMIT 1")
                task = None
                if not lora_running:
                    task = fetch_one(conn,
                        "SELECT * FROM generation_tasks WHERE status IN ('queued','retrying') "
                        "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                        "ORDER BY priority DESC, created_at ASC LIMIT 1",
                        (int(time.time()),))
            finally:
                conn.close()
            if task:
                try:
                    _serve_one(row_to_dict(task))
                except Exception as e:
                    try:
                        c2 = get_conn()
                        try:
                            _mark_failed(c2, row_to_dict(task), "Worker 异常：" + str(e)[:160])
                            c2.commit()
                        finally:
                            c2.close()
                    except Exception:
                        pass
                continue
            # 文生图任务队列（同样受 LoRA 训练互斥约束）
            iconn = get_conn()
            try:
                itask = None
                if not lora_running:
                    itask = fetch_one(iconn,
                        "SELECT * FROM image_tasks WHERE status IN ('queued','retrying') "
                        "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                        "ORDER BY priority DESC, created_at ASC LIMIT 1",
                        (int(time.time()),))
            finally:
                iconn.close()
            if itask:
                try:
                    _serve_image_one(row_to_dict(itask))
                except Exception as e:
                    try:
                        c3 = get_conn()
                        try:
                            c3.execute("UPDATE image_tasks SET status='failed', error_message=? WHERE task_id=?",
                                       ("Worker 异常：" + str(e)[:160], itask["task_id"]))
                            c3.commit()
                        finally:
                            c3.close()
                    except Exception:
                        pass
                continue
            # ---- LoRA 训练任务队列（不受生成互斥约束，独立消费）----
            lconn = get_conn()
            try:
                ltask = fetch_one(lconn,
                    "SELECT * FROM lora_train_tasks WHERE status IN ('queued','retrying') "
                    "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                    "ORDER BY created_at ASC LIMIT 1",
                    (int(time.time()),))
            finally:
                lconn.close()
            if ltask:
                try:
                    lora_runner.serve_lora_training(row_to_dict(ltask))
                except Exception as e:
                    try:
                        c4 = get_conn()
                        try:
                            c4.execute(
                                "UPDATE lora_train_tasks SET status='failed', error_message=? "
                                "WHERE id=? AND status='running'",
                                ("Worker 异常：" + str(e)[:160], ltask["task_id"]))
                            c4.commit()
                        finally:
                            c4.close()
                    except Exception:
                        pass
                continue
        except Exception:
            # 队列读取异常：短暂退避后继续，不退出线程
            pass
        # 手册 §7.2：刷新队列深度 / 活跃运行数指标
        try:
            mconn = get_conn()
            try:
                pending = fetch_one(mconn,
                    "SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status IN ('queued','retrying'))"
                    " + (SELECT COUNT(*) FROM image_tasks WHERE status IN ('queued','retrying')) AS c")
                running = fetch_one(mconn,
                    "SELECT (SELECT COUNT(*) FROM generation_tasks WHERE status='running')"
                    " + (SELECT COUNT(*) FROM image_tasks WHERE status='running') AS c")
                metrics.set_queue_depth((pending or {}).get("c", 0) or 0)
                metrics.set_active_runs((running or {}).get("c", 0) or 0)
            finally:
                mconn.close()
        except Exception:
            pass
        _stop_event.wait(POLL_INTERVAL)


def _supervisor_loop():
    """看门狗监督线程：gen-worker 主循环若死亡自动重建，避免 queued 任务永久冻结。

    根因：gen-worker 是单 daemon 线程，一旦因未捕获的 BaseException（如 MemoryError、
    C 扩展崩溃、进程内异常）退出，轮询停止，所有 queued/retrying 任务永久冻结，
    只能靠人工重启后端（本仓库实测冻结 18 分钟）。监督线程每 _SUPERVISOR_INTERVAL
    检查 worker 存活，死亡即重建并 recover() 复位崩溃遗留的 running 任务。
    若 worker 存活但心跳陈旧（阻塞在单次生成），仅打 ERROR 告警（Python 无法杀线程），
    由既有的 ComfyUI/任务超时与 30min 看门狗兜底释放。
    """
    while not _stop_event.is_set():
        try:
            global _worker_thread
            t = _worker_thread
            if t is None or not t.is_alive():
                logger.warning("[worker-supervisor] gen-worker 线程不在运行（t=%s），重建中", t)
                try:
                    recover()
                except Exception:
                    pass
                _worker_thread = threading.Thread(
                    target=_loop, name="gen-worker", daemon=True)
                _worker_thread.start()
                logger.info("[worker-supervisor] gen-worker 已重建并恢复轮询")
            else:
                beat = _worker_last_beat
                if beat and (time.time() - beat) > _WORKER_STALE_SECS:
                    logger.error(
                        "[worker-supervisor] gen-worker 心跳陈旧 %.0fs，疑似阻塞在单次生成；"
                        "若持续无进展请重启后端", time.time() - beat)
        except Exception:
            pass
        _stop_event.wait(_SUPERVISOR_INTERVAL)


def recover():
    """CLOSE-01 崩溃恢复：把上次进程退出遗留的 running 任务复位为 queued。"""
    conn = get_conn()
    try:
        n = conn.execute(
            "UPDATE generation_tasks SET status='queued' WHERE status='running'").rowcount
        n2 = conn.execute(
            "UPDATE image_tasks SET status='queued' WHERE status='running'").rowcount
        n3 = conn.execute(
            "UPDATE lora_train_tasks SET status='queued' WHERE status='running'").rowcount
        conn.commit()
        if n or n2 or n3:
            log_operation(conn, "worker_recover", "system", None,
                          "复位 %d 个崩溃遗留 running 任务为 queued（含文生图 %d / LoRA训练 %d）"
                          % (n, n2, n3))
            conn.commit()
    finally:
        conn.close()


def start():
    global _worker_thread
    _stop_event.clear()
    recover()
    _worker_thread = threading.Thread(target=_loop, name="gen-worker", daemon=True)
    _worker_thread.start()
    # 启动监督线程：gen-worker 死亡自动重建，避免队列永久冻结
    global _supervisor_thread
    if _supervisor_thread is None or not _supervisor_thread.is_alive():
        _supervisor_thread = threading.Thread(
            target=_supervisor_loop, name="gen-worker-supervisor", daemon=True)
        _supervisor_thread.start()


def stop():
    _stop_event.set()
