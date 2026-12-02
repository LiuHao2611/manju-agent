# -*- coding: utf-8 -*-
"""Layer 0：ComfyUI 基础设施服务（手册 SPEC-DIR-001 §2.1）。

职责：封装 ComfyUI 原生 HTTP 接口，供上层（意图翻译引擎产出工作流后）提交与取回，
不掺杂任何节点拼装逻辑（节点拼装归意图翻译引擎 + 模板，铁律 1.2）。

封装接口：
  - /prompt        提交工作流，返回 prompt_id
  - /upload/image  上传参考图 / 首帧锚点图，返回 ComfyUI 内部文件名
  - /history/<id>  轮询取回执行结果与输出图

与现有 ai_local._comfy_run 的关系：本服务是「原生端点封装」的单一归属；
ai_local 的历史轮询逻辑后续将逐步委托本服务（目前并存，不破坏已验证出图）。
"""
import os
import io
import time
import json
import logging
import urllib.request
import urllib.error

logger = logging.getLogger("ai_local.comfyui")

DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
_HTTP_MAX_RETRIES = 3
_HTTP_BACKOFF_BASE = 1.0

# 断联判定：连续 N 次轮询请求失败才判「ComfyUI 断联」（偶发抖动不判死，CLOSE-03 精神）
_DISCONNECT_FAILS = 6
# 绝对护栏：ComfyUI 一直可达但任务永不落 history（异常卡死）的保底上限（默认 2h）；
# 正常执行中的任务不受 240s 旧超时截断（用户需求：只要在执行就不做超时处理）
_ABSOLUTE_CAP_SECONDS = 2 * 3600


def _resolve_url(base_url=None):
    if base_url:
        return base_url.rstrip("/")
    env = os.environ.get("MANJU_COMFY_URL")
    if env:
        return env.rstrip("/")
    return DEFAULT_COMFY_URL


def _safe_body(data, limit=4000):
    """请求体安全转字符串（ComfyUI 工作流可能很大，需截断）。"""
    try:
        if isinstance(data, (bytes, bytearray)):
            return bytes(data).decode("utf-8", "ignore")[:limit]
        return str(data)[:limit]
    except Exception:
        return ""


def _http_post(url, data_bytes, headers, timeout):
    """统一留痕（铁律：所有调用模型的操作必须打印详细日志）。

    ComfyUI（本地出图）所有调用都经过本函数，在此记录请求体、响应体、
    耗时与失败原因。此前失败只抛 RuntimeError 不打日志，日志里看不到
    ComfyUI 的真实返回，排障只能靠猜。
    """
    last = None
    _t0 = time.time()
    for attempt in range(_HTTP_MAX_RETRIES):
        try:
            req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "ignore")
            logger.info(json.dumps({
                "event": "comfyui_http_ok",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "request": _safe_body(data_bytes),
                "response": raw[:4000],
            }, ensure_ascii=False))
            return raw
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:500]
            logger.error(json.dumps({
                "event": "comfyui_http_error",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "http_code": getattr(e, "code", None),
                "error": detail,
                "request": _safe_body(data_bytes),
            }, ensure_ascii=False))
            raise RuntimeError("ComfyUI HTTP %s @ %s: %s" % (e.code, url, detail))
        except Exception as e:  # 网络抖动 -> 指数退避重试（CLOSE-03 精神）
            last = e
            logger.error(json.dumps({
                "event": "comfyui_http_error",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "exc_type": type(e).__name__,
                "error": str(e)[:800],
                "request": _safe_body(data_bytes),
            }, ensure_ascii=False))
            time.sleep(_HTTP_BACKOFF_BASE * (2 ** attempt))
    raise RuntimeError("ComfyUI 请求失败(%s): %s" % (url, last))


def _http_get(url, timeout):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:500]
        raise RuntimeError("ComfyUI HTTP %s @ %s: %s" % (e.code, url, detail))
    except Exception as e:
        raise RuntimeError("ComfyUI 请求失败(%s): %s" % (url, e))


class ComfyUIService:
    """ComfyUI 服务封装（单例语义，无状态）。"""

    def __init__(self, base_url=None):
        self.base_url = _resolve_url(base_url)

    # ---- §2.1 三个原生接口封装 ----

    def submit_prompt(self, wf, client_id="manju_local", timeout=120):
        """POST /prompt，提交工作流字典，返回 prompt_id。"""
        payload = json.dumps({"prompt": wf, "client_id": client_id}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        body = _http_post(self.base_url + "/prompt", payload, headers, timeout)
        pid = json.loads(body).get("prompt_id")
        if not pid:
            raise RuntimeError("ComfyUI 未返回 prompt_id")
        return pid

    def upload_image(self, image_path, name=None, subfolder="", timeout=60):
        """POST /upload/image，上传本地图，返回 ComfyUI 内部文件名（供 LoadImage 引用）。"""
        if not os.path.isfile(image_path):
            raise RuntimeError("待上传图片不存在: %s" % image_path)
        boundary = "----manju_boundary_%f" % time.time()
        buf = io.BytesIO()
        fname = name or os.path.basename(image_path)
        with open(image_path, "rb") as f:
            raw = f.read()
        buf.write(("--%s\r\n" % boundary).encode())
        buf.write(('Content-Disposition: form-data; name="image"; filename="%s"\r\n' % fname).encode())
        buf.write(b"Content-Type: image/png\r\n\r\n")
        buf.write(raw)
        buf.write(b"\r\n")
        buf.write(("--%s\r\n" % boundary).encode())
        buf.write(b'Content-Disposition: form-data; name="subfolder"\r\n\r\n')
        buf.write(subfolder.encode())
        buf.write(b"\r\n")
        buf.write(("--%s--\r\n" % boundary).encode())
        headers = {"Content-Type": "multipart/form-data; boundary=%s" % boundary}
        body = _http_post(self.base_url + "/upload/image", buf.getvalue(), headers, timeout)
        resp = json.loads(body)
        # ComfyUI 返回 {name, subfolder, type}，LoadImage 只需 name
        return resp.get("name") or fname

    def get_history(self, prompt_id, timeout=10):
        """GET /history/<prompt_id>，返回原始 history 节点字典。"""
        return json.loads(_http_get(self.base_url + "/history/" + prompt_id, timeout))

    def download_image(self, filename, dest_path, subfolder="", img_type="output", timeout=60):
        """GET /view 下载指定图像到本地路径（兼容 output/temp 类型）；成功返回 True。"""
        import urllib.parse
        qs = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": img_type})
        try:
            with urllib.request.urlopen(self.base_url + "/view?" + qs, timeout=timeout) as r:
                data = r.read()
            if not data:
                return False
            os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
            with open(dest_path, "wb") as f:
                f.write(data)
            return os.path.isfile(dest_path)
        except Exception:
            return False

    # ---- 便捷：提交 + 轮询取回首张输出图（供 ai_local 迁移使用）----

    def wait_for_output(self, prompt_id, output_dir, timeout=None, poll=3,
                        on_progress=None, _sleep_fn=None):
        """轮询 history 直到任务终态，返回首张输出图绝对路径。

        等待策略（用户需求 2026-08-20）：只要 ComfyUI 还在执行当前任务就一直等，
        不做固定超时截断；仅两种情况失败：
          ① 任务执行失败（history status=error）
          ② ComfyUI 断联（连续 _DISCONNECT_FAILS 次轮询请求失败）
        timeout 参数仅保留兼容，不再截断执行中的任务；绝对护栏 _ABSOLUTE_CAP_SECONDS
        防异常卡死。on_progress(elapsed_seconds, note) 每轮回调（供前台实时显示已等待时长）。
        """
        sleep_fn = _sleep_fn or time.sleep
        os.makedirs(output_dir, exist_ok=True)
        started = time.time()
        fails = 0
        last_report = 0.0
        while True:
            elapsed = time.time() - started
            if elapsed > _ABSOLUTE_CAP_SECONDS:
                raise RuntimeError(
                    "ComfyUI 任务异常：%ds 内始终可达但未产出结果（可能卡死），已终止等待" % int(elapsed))
            try:
                h = self.get_history(prompt_id)
                fails = 0
            except Exception:
                fails += 1
                if fails >= _DISCONNECT_FAILS:
                    raise RuntimeError(
                        "ComfyUI 断联（连续 %d 次轮询失败，已等待 %ds）：请检查 ComfyUI 服务后重试"
                        % (fails, int(elapsed)))
                sleep_fn(poll)
                continue
            if prompt_id in h:
                node = h[prompt_id]
                st = node.get("status", {})
                if st.get("status_str") == "error" or st.get("completed") is False:
                    msgs = st.get("messages", [])
                    err_txt = "; ".join(str(m[1]) for m in msgs
                                        if isinstance(m, (list, tuple)) and len(m) > 1)[:600] or "未知执行错误"
                    raise RuntimeError("ComfyUI 执行错误: %s" % err_txt)
                for node_id, node_out in node.get("outputs", {}).items():
                    for im in (node_out.get("images") or []):
                        fn = im.get("filename")
                        if not fn:
                            continue
                        sub = im.get("subfolder") or ""
                        p = os.path.join(output_dir, sub, fn) if sub else os.path.join(output_dir, fn)
                        if os.path.isfile(p):
                            return p
                        # 兑底：图在 ComfyUI 自己的 output/temp 目录（如 PreviewImage 落 temp），
                        # 直接经 /view 下载到 output_dir，不依赖目录映射
                        if self.download_image(fn, p, subfolder=sub, img_type=im.get("type") or "output"):
                            return p
                raise RuntimeError("ComfyUI 执行完成但未产出图像文件")
            # 任务仍在排队/执行：不超时，按需上报已等待时长（前台实时可见）
            if on_progress is not None and elapsed - last_report >= max(poll, 3):
                last_report = elapsed
                try:
                    on_progress(int(elapsed), "执行中")
                except Exception:
                    pass
            sleep_fn(poll)

    def generate(self, wf, output_dir, client_id="manju_local", timeout=None, on_progress=None):
        """提交并取回：返回首张输出图绝对路径（端到端便捷封装）。

        timeout 仅保留兼容：执行中的任务不做超时截断（见 wait_for_output）。
        """
        pid = self.submit_prompt(wf, client_id=client_id)
        return self.wait_for_output(pid, output_dir, timeout=timeout, on_progress=on_progress)

    def ping(self, timeout=5):
        """探测 ComfyUI 是否在线（对应 comfy_available）。"""
        try:
            _http_get(self.base_url + "/", timeout)
            return True
        except Exception:
            return False

    # ---- 资源目录运行时探测（手册 §2.2 / §4.3）----

    def object_info(self, timeout=10):
        """GET /object_info，返回全部已安装节点类的输入/输出定义字典。

        用于 ResourceCatalog 探测可装节点（CheckpointLoaderSimple / LoraLoader /
        IPAdapter* / ControlNetLoader / VAELoader / 视频采样器等）。
        失败诚实抛 RuntimeError（CLOSE-03 精神），不静默返回空。
        """
        return json.loads(_http_get(self.base_url + "/object_info", timeout))

    def system_stats(self, timeout=10):
        """GET /system_stats，返回显存/算力等硬件信息（手册 §4.3 硬件探测源）。

        典型返回 {"system": {"devices": [{"name","type","index","vram_total",
        "vram_free","vram_total_bytes",...}]}}。失败诚实抛错。
        """
        return json.loads(_http_get(self.base_url + "/system_stats", timeout))

    def free_memory(self, timeout=30):
        """M3 §4.3 优雅释放显存：POST /free，卸载已加载模型（不杀进程）。

        返回 True 表示请求成功；网络/HTTP 异常如实抛出（由调用方决定降级，不静默）。
        """
        payload = json.dumps({"unload_models": True, "unload_loaded_models": True}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        _http_post(self.base_url + "/free", payload, headers, timeout)
        return True

    def interrupt(self, timeout=10):
        """M4 停止当前任务：POST /interrupt，中断 ComfyUI 正在执行的队列（不杀进程）。

        停止即不再继续采样；配合 free_memory() 可将模型从显存/内存卸载，
        避免硬件资源被后台无限占用。返回 True 表示请求成功。
        """
        _http_post(self.base_url + "/interrupt", b"", {"Content-Type": "application/json"}, timeout)
        return True


# 模块级便捷实例（与 ai_local 全局 COMFY_URL 约定一致）
_default_service = None


def get_service(base_url=None):
    global _default_service
    if base_url:
        return ComfyUIService(base_url)
    if _default_service is None:
        _default_service = ComfyUIService()
    return _default_service
