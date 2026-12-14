#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 漫剧工坊 v2 —— 参考 updream / 小云雀 的项目式 AI 视频工作台
零依赖(仅 Python 标准库)。底层调用 manju_agent 的两阶段接口(plan / render)。

页面:
  /projects             项目列表(小云雀式卡片网格)
  /project/{id}         项目工作台(updream 式三栏: 镜头列表 / 剧本分镜编辑 / 预览)
  /project/{id}/assets  素材库(角色/场景图网格 + 提示词浮层)
  /project/{id}/canvas  工作流画布(ComfyUI 同款 LiteGraph 节点编辑器)

启动:  python web_app.py
访问:  http://localhost:8099
前置: Ollama(11434) + 秋叶 ComfyUI(8188) + ffmpeg(on PATH) 已运行。
"""
import os, json, time, threading, urllib.parse, urllib.request, email, shutil, re, sys, socket, subprocess
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging

# 统一日志目录：D:\AI\logs（所有应用日志都落在这里，绝不放 C 盘）
# 可用 MANJU_LOG_DIR 覆盖（与后端一致，指向工作区外可写目录）。
_AI_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # D:\AI
LOG_DIR = os.environ.get("MANJU_LOG_DIR") or os.path.join(_AI_ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
_log_path = os.path.join(LOG_DIR, "web_app.log")
_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s %(message)s", "%Y-%m-%d %H:%M:%S")
_fileh = logging.FileHandler(_log_path, encoding="utf-8"); _fileh.setFormatter(_fmt)
_streamh = logging.StreamHandler(); _streamh.setFormatter(_fmt)
_root = logging.getLogger(); _root.setLevel(logging.INFO)
if not _root.handlers:
    _root.addHandler(_fileh); _root.addHandler(_streamh)
logger = logging.getLogger("web_app")

API_V1_HOST = "http://127.0.0.1:7788"
from manju_agent import (BASE, extract_docx, parse_scenes_from_tables,
                         parse_scenes_from_text, _extract_title, plan_script,
                         render_video, list_checkpoints, list_motion_models,
                         list_ipadapter_models, list_clip_vision, CKPT, MOTION_MODEL)

HOST, PORT = "0.0.0.0", 8099
OUTPUTS = os.path.join(BASE, "outputs")
PROJECTS_DIR = os.path.join(BASE, "projects")
# 官方 updream 画布前端（独立 SPA，由 /free-canvas 挂载；API 由本地 stub 服务）
OFFICIAL_CANVAS_DIR = os.path.join(BASE, "official_canvas")
OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT = "127.0.0.1", 8765
OFFICIAL_STUB_SCRIPT = os.path.join(OFFICIAL_CANVAS_DIR, "local_server.py")
# WorkBuddy 本地版前端（创意工坊「创作工作台」Tab 的 iframe 宿主，2026-10-18 迁移）
# 静态资源在 workbuddy_ui/app（约 7.6GB），API 全 stub；独立 origin 避免与 Vue 主应用资源冲突。
WORKBUDDY_UI_DIR = os.path.join(BASE, "workbuddy_ui")
WORKBUDDY_UI_SCRIPT = os.path.join(WORKBUDDY_UI_DIR, "server.py")
WORKBUDDY_UI_HOST = "127.0.0.1"
WORKBUDDY_UI_PORT = int(os.environ.get("WB_LOCAL_PORT", "8900"))
UPLOADS_DIR = os.path.join(BASE, ".uploads")
# 前端产物目录：默认 frontend/dist；可用 MANJU_FRONTEND_DIR 覆盖
# （工作区 dist 被宿主锁定不可覆盖时，构建到工作区外再指向此处）。
FRONTEND_DIR = os.environ.get("MANJU_FRONTEND_DIR") or os.path.join(BASE, "frontend", "dist")

# ---- 缩略图缓存（/file?thumb=<size>）----
# 与 server/main.py 保持同一套常量与文件名规则，两侧共用 outputs/thumbs/ 下同一份缓存，
# 并由 tests/unit/test_thumbnail.py 交叉校验，防止两边漂移（此前的坑正是两套 /file 行为不一致）。
THUMB_SIZES = (256, 512, 768)
THUMB_DIR = os.path.join(OUTPUTS, "thumbs")
THUMB_MAX_SRC_BYTES = 64 * 1024 * 1024  # 超大原图跳过缩略图，避免无谓读写放大
_THUMB_EXEC = None  # 懒建：Pillow 编码是 CPU 密集同步操作，放线程池避免饿死请求线程


def _thumb_size(raw):
    """解析 thumb 参数；非白名单尺寸返回 0（等价于不带 thumb，行为与改动前一致）。"""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return 0
    return v if v in THUMB_SIZES else 0


def _build_thumb_sync(src_path, size, dst):
    """生成缩略图：先写 .part 再 os.replace 原子替换（并发下不会读到半张图）。

    任何异常都返回 None，由调用方降级回原图 —— 缩略图只是加速手段，不能让图片打不开。
    """
    global _THUMB_EXEC
    part = dst + ".part"
    try:
        from PIL import Image
    except Exception as e:
        logger.warning("[THUMB] pillow unavailable, fallback original: %s", e)
        return None
    try:
        os.makedirs(THUMB_DIR, exist_ok=True)
        with Image.open(src_path) as im:
            im.thumbnail((size, size), Image.LANCZOS)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            # method=2：与 main.py 同档，实测 73~105ms → 26ms，肉眼无差异
            im.save(part, format="WEBP", quality=80, method=2)
        os.replace(part, dst)
        return dst
    except Exception as e:
        # CLOSE-02：降级回原图必须留痕
        logger.warning("[THUMB] build_failed name=%s size=%s err=%s -> fallback original",
                       os.path.basename(src_path), size, e)
        try:
            if os.path.exists(part):
                os.remove(part)
        except Exception:
            pass
        return None


def _build_thumb_threaded(src_path, size, dst):
    """在线程池里生成缩略图，避免首屏 40 张并发生成把请求线程全占满。

    本服务是 ThreadingHTTPServer（每连接一线程），但 40 个并发编码仍会把线程池拖垮；
    复用一个 max_workers=4 的池，既限流又不阻塞其它请求。
    """
    global _THUMB_EXEC
    # 目录先建好，免得多个 worker 同时 makedirs 抢同一个路径
    os.makedirs(THUMB_DIR, exist_ok=True)
    if _THUMB_EXEC is None:
        import concurrent.futures
        _THUMB_EXEC = concurrent.futures.ThreadPoolExecutor(max_workers=4,
                                                            thread_name_prefix="thumb")
    return _THUMB_EXEC.submit(_build_thumb_sync, src_path, size, dst)


os.makedirs(OUTPUTS, exist_ok=True)
os.makedirs(PROJECTS_DIR, exist_ok=True)
os.makedirs(UPLOADS_DIR, exist_ok=True)

_lock = threading.Lock()
_tasks = {}  # task_id -> state dict


# ----------------------------- 项目数据存储 -----------------------------
class ProjectStore:
    """本地 JSON 文件存储项目。"""
    @staticmethod
    def _path(pid):
        return os.path.join(PROJECTS_DIR, "%s.json" % pid)

    @staticmethod
    def _now():
        return int(time.time() * 1000)

    @classmethod
    def list(cls):
        items = []
        for fn in sorted(os.listdir(PROJECTS_DIR)):
            if not fn.endswith(".json"):
                continue
            p = os.path.join(PROJECTS_DIR, fn)
            try:
                with open(p, "r", encoding="utf-8") as f:
                    prj = json.load(f)
                if prj.get("deleted"):
                    continue
                items.append(cls._summary(prj))
            except Exception:
                pass
        return sorted(items, key=lambda x: x.get("updated_at", 0), reverse=True)

    @classmethod
    def _summary(cls, prj):
        scenes = prj.get("scenes") or []
        cover = None
        run_dir = prj.get("run_dir")
        if run_dir:
            for name in ("final.mp4", "scene_01.mp4", "scene_01.png"):
                cp = os.path.join(OUTPUTS, run_dir, name)
                if os.path.isfile(cp):
                    cover = "/file?run=%s&name=%s" % (run_dir, name)
                    break
        return {
            "id": prj["id"],
            "title": prj.get("title", "未命名项目"),
            "status": prj.get("status", "draft"),
            "scene_count": len(scenes),
            "cover": cover,
            "created_at": prj.get("created_at"),
            "updated_at": prj.get("updated_at"),
        }

    @classmethod
    def create(cls, title="未命名项目", script_text="", mode="simple"):
        pid = "%d" % cls._now()
        prj = {
            "id": pid,
            "title": title,
            "script_text": script_text,
            "script_path": "",
            "mode": mode,
            "scenes": [],
            "refs": [],
            "assets": {"characters": [], "scenes": [], "props": []},
            "status": "draft",
            "run_dir": "",
            "video_url": "",
            "ckpt": CKPT,
            "animated": True,
            "use_ip": False,
            "canvas_state": None,
            "characters": [
                {"id": "c1", "name": "主角", "relation": "主人公", "age": "青年", "notes": "", "refs": []},
            ],
            "chapters": [
                {"id": "ch1", "title": "片段 01", "active": True},
            ],
            "segments": [],
            "story": {"setting": "", "timeline": "", "notes": ""},
            "model_config": {
                "model": "Seedance 2.0 Mini",
                "resolution": "720p",
                "ratio": "16:9",
                "duration": 12,
                "audio": True,
                "seed": -1,
            },
            "output_params": {
                "format": "mp4",
                "fps": 24,
                "codec": "H.264",
                "quality": "标准",
            },
            "palette": [
                {"name": "主色", "color": "#3a5bd9"},
                {"name": "辅色1", "color": "#d9a23a"},
                {"name": "辅色2", "color": "#c23ad9"},
                {"name": "肤色", "color": "#e8c4a2"},
            ],
            "anchors": [],
            "checks": {
                "character_photo": False,
                "storyboard": False,
                "director_guide": False,
                "video_clip": False,
            },
            "created_at": cls._now(),
            "updated_at": cls._now(),
        }
        cls.save(prj)
        return prj

    @classmethod
    def get(cls, pid):
        p = cls._path(pid)
        if not os.path.isfile(p):
            return None
        with open(p, "r", encoding="utf-8") as f:
            prj = json.load(f)
        if prj.get("deleted"):
            return None
        return prj

    @classmethod
    def save(cls, prj):
        prj["updated_at"] = cls._now()
        with open(cls._path(prj["id"]), "w", encoding="utf-8") as f:
            json.dump(prj, f, ensure_ascii=False, indent=2)

    @classmethod
    def delete(cls, pid):
        prj = cls.get(pid)
        if prj:
            prj["deleted"] = True
            cls.save(prj)

    @classmethod
    def update(cls, pid, **fields):
        prj = cls.get(pid)
        if not prj:
            return None
        allowed = {
            "title", "script_text", "mode", "scenes", "refs", "assets",
            "status", "run_dir", "video_url", "ckpt", "animated", "use_ip",
            "canvas_state", "characters", "chapters", "segments", "story",
            "model_config", "output_params", "checks", "palette", "anchors",
            "cover"
        }
        for k, v in fields.items():
            if k in allowed:
                prj[k] = v
        cls.save(prj)
        return prj


# ----------------------------- 任务系统 -----------------------------
def _new_task(project_id=None):
    tid = "%010d" % int(time.time() * 1000)
    with _lock:
        _tasks[tid] = {
            "stage": "queued", "message": "任务已排队，即将开始…",
            "current": 0, "total": 0, "images": [], "video": None,
            "run_dir": None, "done": False, "error": None, "animated": False,
            "title": None, "scenes": None, "project_id": project_id,
        }
    return tid


def _progress(tid, stage, msg, cur, tot):
    with _lock:
        t = _tasks.get(tid)
        if not t:
            return
        t["stage"] = stage
        t["message"] = msg
        t["current"] = cur
        t["total"] = tot
        if stage == "image" and cur > 0 and t["run_dir"]:
            if t.get("animated"):
                url = None
            else:
                name = "scene_%02d.png" % cur
                url = "/file?run=%s&name=%s" % (t["run_dir"], name)
            card = {"url": url, "caption": msg}
            if not any(i["caption"] == card["caption"] for i in t["images"]):
                t["images"].append(card)
        if stage == "done":
            if t["run_dir"]:
                # 实际成片可能是 mp4 或 mov，按存在性选择
                for cand in ("final.mp4", "final.mov"):
                    fp = os.path.join(OUTPUTS, t["run_dir"], cand)
                    if os.path.isfile(fp):
                        t["video"] = "/file?run=%s&name=%s" % (t["run_dir"], cand)
                        break
            t["done"] = True
            # 同步写回项目状态
            if t.get("project_id"):
                prj = ProjectStore.get(t["project_id"])
                if prj:
                    prj["status"] = "done" if t["run_dir"] else "draft"
                    prj["run_dir"] = t["run_dir"] or prj.get("run_dir", "")
                    if t.get("video"):
                        prj["video_url"] = t["video"]
                        if not prj.get("cover"):
                            prj["cover"] = t["video"]
                    ProjectStore.save(prj)
        if stage == "error":
            t["done"] = True
            if t.get("project_id"):
                prj = ProjectStore.get(t["project_id"])
                if prj:
                    prj["status"] = "error"
                    ProjectStore.save(prj)


def _resolve_size(model_config):
    """根据 分辨率+比例 计算 ComfyUI 出图尺寸(向下取整到 64 倍数)。"""
    mc = model_config or {}
    res = str(mc.get("resolution", "720p")).replace("p", "")
    ratio = str(mc.get("ratio", "16:9"))
    try:
        base = int(res)
    except Exception:
        base = 720
    table = {
        "16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1),
    }
    rw, rh = table.get(ratio, (16, 9))
    if rw == rh:
        w = h = base
    elif rw > rh:
        w = base
        h = int(round(base * rh / rw))
    else:
        h = base
        w = int(round(base * rw / rh))
    w = max(64, (w // 64) * 64)
    h = max(64, (h // 64) * 64)
    return w, h


def _resolve_codec_fmt(output_params):
    op = output_params or {}
    fmt = str(op.get("format", "mp4")).lower()
    codec = str(op.get("codec", "H.264")).upper().replace(".", "")
    codec_map = {"H264": "libx264", "H265": "libx265", "HEVC": "libx265",
                 "H.264": "libx264", "H.265": "libx265"}
    return codec_map.get(codec, "libx264"), (fmt if fmt in ("mp4", "mov") else "mp4")


def _start_plan(tid, project_id, text, mode, script_text, script_path):
    try:
        _progress(tid, "plan", "正在解析剧本 / 拆分镜头（AI 推理中，请稍候）…", 0, 1)

        def _on_chunk(partial):
            # 把 Ollama 流式输出实时透传给前端，避免「卡住」错觉
            _progress(tid, "plan", "AI 正在生成分镜与提示词…\n" + partial[-500:], 0, 1)

        title, scenes, meta = plan_script(
            text, mode, script_text or None, script_path or None, on_chunk=_on_chunk)
        with _lock:
            if tid in _tasks:
                _tasks[tid]["title"] = title
                _tasks[tid]["scenes"] = scenes
        # 保存到项目
        prj = ProjectStore.get(project_id)
        if prj:
            prj["title"] = title or prj.get("title", "未命名项目")
            # 镜头归属到第一个章节
            ch_id = (prj.get("chapters") or [{"id": "ch1"}])[0]["id"]
            for i, sc in enumerate(scenes, 1):
                sc["chapter_id"] = ch_id
                sc.setdefault("shot_type", "中景")
                sc.setdefault("camera_move", "固定")
                sc.setdefault("thumb", "")
            prj["scenes"] = scenes
            if meta.get("characters"):
                prj["characters"] = meta["characters"]
            if meta.get("palette"):
                prj["palette"] = meta["palette"]
            if meta.get("story"):
                prj["story"] = meta["story"]
            if meta.get("anchors"):
                prj["anchors"] = meta["anchors"]
            prj["status"] = "draft"
            ProjectStore.save(prj)
        _progress(tid, "done", "分镜与提示词已生成，共 %d 镜" % len(scenes), 1, 1)
    except Exception as e:
        _progress(tid, "error", str(e), 0, 0)


def _start_render(tid, project_id, title, scenes, ckpt, animated, use_ip, ref_files):
    prj = ProjectStore.get(project_id) or {}
    mc = prj.get("model_config", {}) or {}
    op = prj.get("output_params", {}) or {}
    width, height = _resolve_size(mc)
    fps = int(op.get("fps", 24) or 24)
    codec, fmt = _resolve_codec_fmt(op)
    duration_total = sum(int(s.get("duration", 4)) for s in scenes)

    def on_start(outdir):
        with _lock:
            if tid in _tasks:
                _tasks[tid]["run_dir"] = os.path.basename(outdir)
        p = ProjectStore.get(project_id)
        if p:
            p["status"] = "rendering"
            ProjectStore.save(p)
    try:
        with _lock:
            if tid in _tasks:
                _tasks[tid]["animated"] = bool(animated)
        outdir, manifest = render_video(
            title, scenes, ref_files=ref_files, ckpt=ckpt,
            animated=animated, use_ip=use_ip,
            width=width, height=height, fps=fps, codec=codec, fmt=fmt,
            on_progress=lambda s, m, c, t: _progress(tid, s, m, c, t),
            on_start=on_start)
        # 渲染完成后：生成图回流素材库 + 场景缩略图 + 封面
        run = os.path.basename(outdir)
        assets = prj.get("assets", {"characters": [], "scenes": [], "props": []})
        if "scenes" not in assets:
            assets["scenes"] = []
        new_assets = []
        scene_index = 1
        for sc, m in zip(scenes, manifest.get("scenes", [])):
            media = m.get("media", "")
            if not media:
                continue
            url = "/file?run=%s&name=%s" % (run, media)
            sc["thumb"] = url
            kind = m.get("kind", "image")
            new_assets.append({
                "name": "镜头%d" % scene_index,
                "url": url,
                "prompt": sc.get("prompt", ""),
                "caption": sc.get("caption", ""),
                "kind": kind,
                "created_at": int(time.time() * 1000),
            })
            scene_index += 1
        # 合并：替换旧的场景素材，保留角色/道具
        assets["scenes"] = new_assets
        p = ProjectStore.get(project_id)
        if p:
            p["assets"] = assets
            p["scenes"] = scenes
            # 用首镜作为封面
            if new_assets:
                p["cover"] = new_assets[0]["url"]
            ProjectStore.save(p)
    except Exception as e:
        _progress(tid, "error", str(e), 0, 0)


# ----------------------------- HTTP Handler -----------------------------
def _phone_ssh_client_allowed(handler) -> bool:
    """SSH 控制端来源校验（2026-11-30）。

    控制台能执行任意命令（仅黑名单兜底），而 8099 监听 0.0.0.0：
    同一局域网的任何设备都能打开这个页面，所以默认**只允许本机**。
    确实需要从别的机器用时，在 .env 写 `PHONE_SSH_ALLOW_LAN=1` 再重启 8099。
    """
    if (os.environ.get("PHONE_SSH_ALLOW_LAN") or "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    try:
        ip = (handler.client_address or ("", 0))[0]
    except Exception:
        return False
    return ip in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _parse_multipart(self):
        ctype = self.headers.get("Content-Type", "")
        out = {"fields": {}, "files": {}}
        if not ctype.startswith("multipart/form-data"):
            return out
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        head = ("Content-Type: " + ctype + "\r\nMIME-Version: 1.0\r\n").encode("utf-8")
        msg = BytesParser(policy=default).parsebytes(head + raw)
        for p in msg.walk():
            if p.is_multipart():
                continue
            cd = p.get("Content-Disposition", "") or ""
            name = None
            fn = p.get_filename()
            import re as _re
            m = _re.search(r'name="([^"]+)"', cd)
            if m:
                name = m.group(1)
            if not name:
                continue
            data = p.get_payload(decode=True) or b""
            if fn:
                out["files"].setdefault(name, []).append((fn, data))
            else:
                out["fields"][name] = data.decode("utf-8", "ignore").strip()
        return out

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8", "ignore"))
        except Exception:
            return {}

    # ---------------- 官方画布 API 反代（→ 本地 stub 8765） ----------------
    # 仅匹配官方画布专属端点集，不劫持 Vue 应用自身 API（/api/projects 列表、/api/status 等）。
    _OFFICIAL_API_PREFIXES = (
        "/api/canvas-nodes", "/api/ai/", "/api/asset-nodes", "/api/assets",
        "/api/skills", "/api/member/", "/api/notifications", "/api/kv-config",
        "/api/gray/", "/api/credit", "/api/auth/", "/agent/", "/api/upload",
        "/upload/presign", "/outputs",
    )
    _OFFICIAL_API_EXACT = {
        "/api/user-settings", "/api/user-agent-settings", "/api/frontend-config",
        "/api/client-config", "/api/voice-library", "/api/project-folders",
        "/api/fission/config",
        "/api/auth/me", "/api/user/account", "/api/user/detail",
        "/api/auth/google/oauth-url",
    }

    def _is_official_api(self, path):
        if path in self._OFFICIAL_API_EXACT:
            return True
        if any(path.startswith(x) for x in self._OFFICIAL_API_PREFIXES):
            return True
        # 官方项目 id（18 位数字）的项目详情/设置 → 官方画布打开项目用
        if re.match(r"^/api/projects/\d{16,}$", path):
            return True
        # 项目设置（画布前端 settings 请求，含 canvasSize —— 节点拖动辅助线基准）
        if re.match(r"^/api/projects/\d{16,}/settings$", path):
            return True
        # 官方画布 SPA 的项目列表/创建（GET /api/projects?page=... 与 POST /api/projects）：
        # 本地官方 SPA 的请求带 Authorization: Bearer local-demo-token（stub 登录态），
        # 依此与 Vue 主项目 API（无 token，ProjectStore 格式）区分，避免官方列表/新建
        # 被 Vue 劫持返回 {id,...} 格式 → 官方前端解析不到 project_id → "打开项目失败"。
        if path == "/api/projects":
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer local-demo-token"):
                return True
        return False

    def _proxy_official(self):
        path = urllib.parse.urlparse(self.path).path
        if not self._is_official_api(path):
            return False
        # SSE 长连接（subscribe / messages-stream）：raw socket 流式转发。
        # 注意：urllib/http.client 对"无 Content-Length 的 keep-alive SSE 响应"读取不可靠
        # （curl/raw socket 稳定），故此类请求完全绕过 urllib，直接 socket 直连 stub 转发。
        if self.command in ("GET", "POST") and ("/subscribe" in self.path or "messages/stream" in self.path):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            sock = None
            try:
                import socket as _socket
                sock = _socket.create_connection((OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT), timeout=30)
                try:
                    with open(r"D:\AI\manju_agent\.tmp\_proxy_dbg.log", "a", encoding="utf-8") as _f:
                        _f.write("PXSSE enter %s %s\n" % (self.command, self.path[:100]))
                except Exception:
                    pass
                # POST stream: LLM long generation no read timeout (30s cutoff swallowed replies)
                if self.command == "POST":
                    sock.settimeout(None)
                else:
                    # GET subscribe：8765 侧 180s 轮询 + 15s 心跳保持活性，
                    # 30s 读超时会掐断长连接导致第二次 canvas_updated 推送丢失（画布"处理中"卡死）
                    sock.settimeout(300)
                auth = self.headers.get("Authorization", "")
                _body = b""
                _cl = self.headers.get("Content-Length")
                if _cl:
                    _body = self.rfile.read(int(_cl))
                if self.command == "POST":
                    req = ("POST %s HTTP/1.1\r\nHost: %s:%d\r\nAccept: */*\r\n"
                           "Authorization: %s\r\nContent-Type: application/json\r\n"
                           "Content-Length: %d\r\nConnection: close\r\n\r\n"
                           % (self.path, OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT, auth, len(_body)))
                else:
                    req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nAccept: */*\r\n"
                           "Authorization: %s\r\nConnection: close\r\n\r\n"
                           % (self.path, OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT, auth))
                sock.sendall(req.encode("utf-8") + _body)
                head = b""
                while b"\r\n\r\n" not in head:
                    ch = sock.recv(2048)
                    if not ch:
                        break
                    head += ch
                rest = head.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in head else b""
                if rest:
                    self.wfile.write(rest)
                    self.wfile.flush()
                _total = len(rest)
                _n = 0
                while True:
                    ch = sock.recv(8192)
                    if not ch:
                        break
                    self.wfile.write(ch)
                    self.wfile.flush()
                    _total += len(ch)
                    _n += 1
                # 根治 loading 残留：转发完强制关闭与浏览器的连接。
                # 官方 8765 直连是 HTTP/1.0 默认 close（流结束连接关闭，前端 fetch
                # reader.read() 拿到 done）；反代此前发 keep-alive + 不关连接，
                # 前端 f.read() 永不 done → isTaskRunning/isGenerating 无法清除。
                self.close_connection = True
                try:
                    with open(r"D:\AI\manju_agent\.tmp\_proxy_dbg.log", "a", encoding="utf-8") as _f:
                        _f.write("PXSSE done %s total=%d chunks=%d head=%d\n" % (self.path[:80], _total, _n, len(head)))
                except Exception:
                    pass
            except Exception as e:
                try:
                    with open(r"D:\AI\manju_agent\.tmp\_proxy_dbg.log", "a", encoding="utf-8") as _f:
                        _f.write("proxy SSE ERR %s: %s\n" % (self.path[:80], e))
                except Exception:
                    pass
            finally:
                if sock:
                    try:
                        sock.close()
                    except Exception:
                        pass
            return True
        # 非 GET 请求（POST/PUT/DELETE...）：http.client 流式转发。
        # getresponse() 读响应头 + fp.read1() 逐块流式转发：
        # SSE 响应（LLM 长生成）不设 30s 总超时吞回复，客户端可实时收到增量事件；
        # 每块读超时 30s（LLM 停顿兜底，8765 侧用户消息已先落库，断流不丢消息）。
        def _dbg(m):
            try:
                import time as _tt
                with open(r"D:\AI\manju_agent\.tmp\_proxy_dbg.log", "a", encoding="utf-8") as _f:
                    _f.write("PXDBG %.3f %s %s %s\n" % (_tt.time(), self.command, self.path[:60], m))
            except Exception:
                pass

        try:
            _dbg("enter")
            body = b""
            cl = self.headers.get("Content-Length")
            if cl:
                body = self.rfile.read(int(cl))
            _dbg("body_read len=%d" % len(body))
            hdrs = {}
            for h in self.headers:
                if h.lower() in ("host", "content-length", "connection", "transfer-encoding", "expect"):
                    continue
                hdrs[h] = self.headers[h]
            import http.client as _hc
            conn = _hc.HTTPConnection(OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT, timeout=30)
            conn.request(self.command, self.path, body=body, headers=hdrs)
            resp = conn.getresponse()
            _dbg("upstream status=%d" % resp.status)
            # SSE（LLM 长生成）不设读超时：LLM 生成停顿/长文本 >30s 时禁止断流吞回复
            # （8765 侧用户消息已先落库，断流不丢消息；此设置确保正文完整到达前端）
            _ct = resp.getheader("Content-Type") or ""
            if "text/event-stream" in _ct.lower():
                try:
                    conn.sock.settimeout(None)
                    _dbg("sse no-timeout")
                except Exception:
                    pass
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in ("transfer-encoding", "connection", "keep-alive", "content-length"):
                    continue
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                while True:
                    try:
                        chunk = resp.fp.read1(65536)
                    except Exception:
                        break
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            conn.close()
            _dbg("done")
        except Exception as e:
            try:
                with open(r"D:\AI\manju_agent\.tmp\_proxy_dbg.log", "a", encoding="utf-8") as _f:
                    _f.write("proxy POST ERR %s: %s\n" % (self.path[:80], e))
            except Exception:
                pass
            try:
                self._send(502, json.dumps({"error": "official canvas api proxy error", "detail": str(e)}, ensure_ascii=False))
            except Exception:
                pass
        return True

    def _proxy_v1(self):
        if not self.path.startswith("/api/v1"):
            return False
        url = API_V1_HOST + self.path
        try:
            body = None
            cl = self.headers.get("Content-Length")
            if cl:
                body = self.rfile.read(int(cl))
            req = urllib.request.Request(url, data=body, method=self.command,
                                         headers={h: self.headers[h] for h in self.headers if h.lower() not in ("host", "content-length")})
            with urllib.request.urlopen(req, timeout=1800) as resp:
                self.send_response(resp.status)
                for h, v in resp.headers.items():
                    if h.lower() not in ("transfer-encoding", "content-length", "connection"):
                        self.send_header(h, v)
                data = resp.read()
                self.send_header("Content-Length", len(data))
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            data = e.read()
            self.send_header("Content-Length", len(data))
            self.end_headers()
            self.wfile.write(data)
        except urllib.error.URLError as e:
            # 连不上上游 = 后端没启动。这与「接口返回业务错误」是两件事，
            # 不能把 Python 异常原文（WinError 10061）甩给界面。
            self._send(503, json.dumps({
                "code": 50301,
                "message": "后端服务没在跑（127.0.0.1:7788 连不上）。启动后端后刷新这一页。",
                "data": None,
            }, ensure_ascii=False))
        except Exception as e:
            print("[proxy] api_v1 error: %r" % (e,), flush=True)
            self._send(502, json.dumps({
                "code": 50201,
                "message": "后端代理出错，请稍后重试",
                "data": None,
            }, ensure_ascii=False))
        return True

    def _proxy_ws(self):
        if not self.path.startswith("/ws"):
            return False
        import socket as _sk
        import select as _sel
        target = ("127.0.0.1", 7788)
        lines = [
            "GET %s HTTP/1.1" % self.path,
            "Host: 127.0.0.1:7788",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: %s" % (self.headers.get("Sec-WebSocket-Key") or ""),
            "Sec-WebSocket-Version: %s" % (self.headers.get("Sec-WebSocket-Version") or "13"),
        ]
        for h in self.headers:
            hl = h.lower()
            if hl in ("host", "content-length", "connection", "upgrade",
                      "sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions"):
                continue
            lines.append("%s: %s" % (h, self.headers[h]))
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8", "latin-1")
        up = None
        try:
            up = _sk.create_connection(target, timeout=10)
            up.sendall(req)
            resp_head = b""
            while b"\r\n\r\n" not in resp_head:
                chunk = up.recv(4096)
                if not chunk:
                    break
                resp_head += chunk
            head, _, rest = resp_head.partition(b"\r\n\r\n")
            status_line = head.split(b"\r\n", 1)[0]
            if b" 101 " not in status_line:
                try:
                    up.close()
                except Exception:
                    pass
                self._send(502, json.dumps(
                    {"error": "ws upgrade failed: %s" % status_line.decode("utf-8", "ignore")},
                    ensure_ascii=False))
                return True
            self.send_response_only(101)
            for ln in head.split(b"\r\n")[1:]:
                if not ln:
                    continue
                k, _, v = ln.partition(b":")
                k = k.strip().decode("latin-1")
                v = v.strip().decode("latin-1")
                if k.lower() in ("transfer-encoding", "content-length", "connection"):
                    continue
                self.send_header(k, v)
            self.end_headers()
            if rest:
                try:
                    self.wfile.write(rest)
                    self.wfile.flush()
                except Exception:
                    pass
            self.connection.settimeout(1.0)
            up.settimeout(1.0)
            while True:
                r, _, _ = _sel.select([self.connection, up], [], [], 1.0)
                if not r:
                    continue
                for s in r:
                    try:
                        data = s.recv(65536)
                    except (ConnectionResetError, OSError):
                        data = b""
                    if not data:
                        try:
                            up.close()
                        except Exception:
                            pass
                        try:
                            self.connection.close()
                        except Exception:
                            pass
                        return True
                    if s is self.connection:
                        try:
                            up.sendall(data)
                        except Exception:
                            return True
                    else:
                        try:
                            self.wfile.write(data)
                            self.wfile.flush()
                        except Exception:
                            return True
        except Exception as e:
            try:
                self._send(502, json.dumps({"error": "ws proxy error", "detail": str(e)},
                                           ensure_ascii=False))
            except Exception:
                pass
            return True
        finally:
            if up is not None:
                try:
                    up.close()
                except Exception:
                    pass

    def do_GET(self):
        if self._proxy_ws(): return
        if self._proxy_v1(): return
        if self._proxy_official(): return
        u = urllib.parse.urlparse(self.path)
        p = u.path
        # QQ 官方机器人页：手机（sagit/pmOS）只读实时状态。独立模块，失败结构化返回。
        if p == "/api/phone/status":
            try:
                from server.phone_status import collect_phone_status
                self._send(200, json.dumps(collect_phone_status(), ensure_ascii=False))
            except Exception as _e:
                self._send(200, json.dumps({"ok": False, "error": str(_e)[:300]}, ensure_ascii=False))
            return
        # QQ 官方机器人页：手机状态历史（报表/趋势，只读本机 SQLite）
        if p == "/api/phone/history":
            try:
                from server.phone_status import history
                limit = int(urllib.parse.parse_qs(u.query).get("limit", ["60"])[0])
                self._send(200, json.dumps(history(limit), ensure_ascii=False))
            except Exception as _e:
                self._send(200, json.dumps({"ok": False, "error": str(_e)[:300], "rows": []}, ensure_ascii=False))
            return
        # QQ 官方机器人页：手机日志（路径白名单 + tail 行数受限）
        if p == "/api/phone/logs":
            try:
                from server import phone_ops
                q = urllib.parse.parse_qs(u.query)
                source = q.get("source", ["bot"])[0]
                lines = int(q.get("lines", ["120"])[0])
                self._send(200, json.dumps(phone_ops.read_logs(source, lines), ensure_ascii=False))
            except Exception as _e:
                self._send(200, json.dumps({"ok": False, "error": str(_e)[:300], "text": ""}, ensure_ascii=False))
            return
        # WorkBuddy UI（创意工坊「创作工作台」iframe）健康检查：前端据此决定 iframe 何时挂载
        if p == "/api/workbuddy-ui/status":
            alive = _workbuddy_ui_alive()
            self._send(200, json.dumps({
                "ok": True, "running": alive,
                "host": WORKBUDDY_UI_HOST, "port": WORKBUDDY_UI_PORT,
                "url": "http://%s:%d" % (WORKBUDDY_UI_HOST, WORKBUDDY_UI_PORT),
                "app_url": "http://%s:%d/app" % (WORKBUDDY_UI_HOST, WORKBUDDY_UI_PORT),
                "dir": WORKBUDDY_UI_DIR,
            }, ensure_ascii=False))
            return
        # 官方 updream 画布（/free-canvas 独立 SPA）
        if p == "/free-canvas" or p.startswith("/free-canvas/"):
            self._serve_official_canvas(p)
            return
        # 官方画布 rewrite 后的路径 /canvas（来自 /free-canvas 的 history.replaceState）：
        # 直接服务官方画布，防止用户在该 URL 刷新时被 Vue SPA fallback 接管丢到首页
        if p == "/canvas" or p.startswith("/canvas/"):
            self._serve_official_file("index.html")
            return
        # 官方画布首页/列表页（自由画布内嵌首页）：/projects?fc=1 → 官方 SPA 列表页
        # （URL 已是官方前端路由 /projects，无需 rewrite；Vue 项目中心 /projects 无 fc=1 不受影响）
        if p == "/projects" and "fc=1" in u.query:
            self._serve_official_file("index.html")
            return
        # 演示数据提示页：第三方跳转替换目标（客服/通知外链等）
        if p == "/__demo__":
            demo_html = ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
                         "<title>演示数据</title></head>"
                         "<body style='background:#0f1115;color:#e8eaed;font-family:system-ui;display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                         "<div style='text-align:center'><h2>演示数据</h2>"
                         "<p style='color:#9aa1ad'>本地演示环境：此功能对应的第三方页面未搬运，已改为演示提示。</p>"
                         "<p style='color:#5c6370;font-size:12px'>点击<a href='/' style='color:#7c5cff'>返回首页</a></p></div>"
                         "</body></html>")
            self._send(200, demo_html, ctype="text/html")
            return
        # 静态资源优先（Vite 构建产物在 /assets/）
        if p.startswith("/static/"):
            self._serve_static(p[len("/static/"):])
            return
        # 官方画布静态资源优先：/free-canvas 页面以相对路径引用 assets/seed/img，
        # 在根路径下解析为 /assets/... /seed/...，必须先从 official_canvas 提供，
        # 否则会被下方 Vue /assets/ 分支劫持导致官方 CSS/JS 404（页面只剩静态骨架）。
        if p.startswith(("/assets/", "/seed/", "/img/")):
            rel = p.lstrip("/")
            if os.path.isfile(os.path.join(OFFICIAL_CANVAS_DIR, rel)):
                self._serve_official_file(rel)
                return
        if p.startswith("/assets/"):
            self._serve_static("assets/" + p[len("/assets/"):])
            return
        if p.startswith("/uploads/"):
            self._serve_uploads(p[len("/uploads/"):])
            return
        if p.startswith("/shadiao-assets/"):
            self._serve_static(p[1:])
            return
        # API
        if p == "/api/projects":
            self._send(200, json.dumps(ProjectStore.list(), ensure_ascii=False))
        elif p.startswith("/api/projects/"):
            self._api_projects_get(u.path)
        elif p == "/api/models":
            self._send(200, json.dumps({
                "checkpoints": list_checkpoints(),
                "default": CKPT if CKPT in list_checkpoints() else (list_checkpoints()[0] if list_checkpoints() else ""),
                "animatediff": len(list_motion_models()) > 0,
                "ipadapter": (len(list_ipadapter_models()) > 0 and len(list_clip_vision()) > 0),
                "motion_model": MOTION_MODEL,
            }, ensure_ascii=False))
        elif p == "/api/status":
            q = urllib.parse.parse_qs(u.query)
            tid = (q.get("task_id") or [""])[0]
            with _lock:
                t = _tasks.get(tid)
                if not t:
                    self._send(404, json.dumps({"error": "未知任务"}))
                    return
                data = dict(t)
            self._send(200, json.dumps(data, ensure_ascii=False))
        elif p == "/file":
            self._serve_file(u.query)
        elif p == "/__version__":
            # #D2：返回当前 dist chunk hash + mtime + 是否有新代码标记，让用户验证浏览器拿到的是不是新版本
            try:
                import re, time as _t
                idx_p = os.path.join(FRONTEND_DIR, "index.html")
                chunk, chunk_mtime = "", 0
                if os.path.isfile(idx_p):
                    txt = open(idx_p, encoding='utf-8').read()
                    m = re.search(r'/assets/index-([A-Za-z0-9_-]+)\.js', txt)
                    if m:
                        chunk = m.group(1)
                        cp = os.path.join(FRONTEND_DIR, "assets", f"index-{chunk}.js")
                        if os.path.isfile(cp):
                            chunk_mtime = int(os.path.getmtime(cp))
                cp = os.path.join(FRONTEND_DIR, "assets", f"index-{chunk}.js") if chunk else ""
                has_new_code = False
                if os.path.isfile(cp):
                    txt2 = open(cp, encoding='utf-8', errors='ignore').read()
                    has_new_code = ("loadSynthHistory" in txt2) and ("synth-player-card" in txt2)
                self._send(200, json.dumps({
                    "frontend_dir": FRONTEND_DIR,
                    "chunk": chunk,
                    "chunk_mtime": chunk_mtime,
                    "chunk_mtime_iso": _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(chunk_mtime)) if chunk_mtime else "",
                    "has_new_code": has_new_code,
                    "pid": 18032,  # 进程 PID，让用户对照
                    "msg": "✅ 新版（#277 完整视频播放器已部署）" if has_new_code else "❌ 旧版（请硬刷新或清缓存）",
                }, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
        else:
            # SPA history 回退: 一律返回 index.html
            self._serve_index()

    def _api_projects_get(self, path):
        parts = path.split("/")
        pid = parts[3]
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        self._send(200, json.dumps(prj, ensure_ascii=False))

    def do_POST(self):
        if self._proxy_v1(): return
        if self._proxy_official(): return
        u = urllib.parse.urlparse(self.path)
        # QQ 官方机器人页：SSH 控制端（主机固定手机 + 危险命令黑名单 + 审计 + cwd 保持）
        #
        # 2026-11-30：官方页左侧活动栏新增「SSH」页，需要真正的交互式控制台
        # （多行脚本 / cd 保持 / sudo 自动喂口令），旧的 ssh_exec 只能单行、无 sudo。
        # 端点路径保持不变，内部换成 phone_ops.ssh_console（超集），响应体保留
        # stdout/stderr 两个旧键，任何老调用方都不会被打断。
        if u.path == "/api/phone/ssh":
            try:
                from server import phone_ops
                if not _phone_ssh_client_allowed(self):
                    self._send(403, json.dumps({
                        "ok": False,
                        "error": "SSH 控制端默认只允许本机访问。若确需局域网使用，"
                                 "请在 .env 设置 PHONE_SSH_ALLOW_LAN=1 后重启 8099。",
                    }, ensure_ascii=False))
                    return
                body = self._read_json() or {}
                r = phone_ops.ssh_console(
                    body.get("command") or body.get("script") or "",
                    body.get("cwd") or "~",
                    body.get("timeout") or phone_ops.CONSOLE_TIMEOUT,
                )
                r.setdefault("stdout", r.get("out", ""))
                r.setdefault("stderr", r.get("err", ""))
                self._send(200, json.dumps(r, ensure_ascii=False))
            except Exception as _e:
                self._send(200, json.dumps({"ok": False, "error": str(_e)[:300]}, ensure_ascii=False))
            return
        # QQ 官方机器人页：WiFi 管理（断网时用 USB RNDIS 救急链路重连 WiFi）
        # 复用与 SSH 控制端相同的来源门禁：默认只许本机，局域网需 PHONE_SSH_ALLOW_LAN=1。
        if u.path == "/api/phone/wifi":
            try:
                from server import phone_ops
                if not _phone_ssh_client_allowed(self):
                    self._send(403, json.dumps({
                        "ok": False,
                        "error": "WiFi 管理默认只允许本机访问。若确需局域网使用，"
                                 "请在 .env 设置 PHONE_SSH_ALLOW_LAN=1 后重启 8099。",
                    }, ensure_ascii=False))
                    return
                body = self._read_json() or {}
                action = (body.get("action") or "status").strip().lower()
                link = body.get("link") or "auto"
                if action == "connect":
                    r = phone_ops.wifi_connect(body.get("name") or "", link, body.get("password"))
                elif action == "reboot":
                    # 重启手机：强制 USB + 后端二次确认闸（armed 必须精确为 True）
                    r = phone_ops.reboot_phone(
                        armed=(body.get("armed") is True),
                        delay=int(body.get("delay") or 1),
                    )
                elif action == "diagnose":
                    r = phone_ops.connect_diagnose()
                else:
                    r = phone_ops.wifi_status(link, scan=bool(body.get("scan", True)),
                                              force_scan=bool(body.get("force_scan", False)))
                self._send(200, json.dumps(r, ensure_ascii=False))
            except Exception as _e:
                self._send(200, json.dumps({"ok": False, "error": str(_e)[:300]}, ensure_ascii=False))
            return
        # WorkBuddy UI 拉起（创意工坊工作台 iframe 首次打开时调用；已在跑则直接返回）
        if u.path == "/api/workbuddy-ui/ensure":
            ok = _ensure_workbuddy_ui(wait=True, timeout=15.0)
            self._send(200 if ok else 503, json.dumps({
                "ok": bool(ok), "running": ok,
                "app_url": "http://%s:%d/app" % (WORKBUDDY_UI_HOST, WORKBUDDY_UI_PORT),
                "port": WORKBUDDY_UI_PORT,
                "error": "" if ok else "WorkBuddy UI 启动失败，请查看 workbuddy_ui/logs/srv_stdout.log",
            }, ensure_ascii=False))
            return
        if u.path == "/api/projects":
            body = self._read_json()
            prj = ProjectStore.create(title=body.get("title", "未命名项目"),
                                      script_text=body.get("script_text", ""),
                                      mode=body.get("mode", "simple"))
            self._send(200, json.dumps(prj, ensure_ascii=False))
            return

        if not u.path.startswith("/api/projects/"):
            if u.path == "/api/dify/run":
                self._dify_run()
                return
            self._send(404, json.dumps({"error": "not found"}))
            return

        parts = u.path.split("/")
        if len(parts) < 4:
            self._send(404, json.dumps({"error": "not found"}))
            return
        pid = parts[3]
        action = parts[4] if len(parts) > 4 else ""

        if action == "parse_script":
            self._parse_script(pid)
        elif action == "plan":
            self._plan(pid)
        elif action == "render":
            self._render(pid)
        elif action == "refs":
            self._upload_refs(pid)
        elif action == "assets":
            self._upload_assets(pid)
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_PUT(self):
        if self._proxy_v1(): return
        if self._proxy_official(): return
        u = urllib.parse.urlparse(self.path)
        if not u.path.startswith("/api/projects/"):
            self._send(404, json.dumps({"error": "not found"}))
            return
        parts = u.path.split("/")
        if len(parts) < 4:
            self._send(404, json.dumps({"error": "not found"}))
            return
        pid = parts[3]
        body = self._read_json()
        prj = ProjectStore.update(pid, **body)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        self._send(200, json.dumps(prj, ensure_ascii=False))

    def do_PATCH(self):
        if self._proxy_v1(): return
        if self._proxy_official(): return
        self._send(404, json.dumps({"error": "not found"}))

    def do_DELETE(self):
        if self._proxy_v1(): return
        if self._proxy_official(): return
        u = urllib.parse.urlparse(self.path)
        if not u.path.startswith("/api/projects/"):
            self._send(404, json.dumps({"error": "not found"}))
            return
        parts = u.path.split("/")
        if len(parts) < 4:
            self._send(404, json.dumps({"error": "not found"}))
            return
        pid = parts[3]
        if len(parts) >= 5 and parts[4] == "refs":
            idx = int(parts[5]) if len(parts) > 5 else -1
            self._delete_ref(pid, idx)
            return
        ProjectStore.delete(pid)
        self._send(200, json.dumps({"ok": True}, ensure_ascii=False))

    # ---------------- 业务方法 ----------------
    def _parse_script(self, pid):
        mp = self._parse_multipart()
        files = mp["files"]
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return

        script_text = ""
        title = prj.get("title", "")
        scenes = []
        for fn, data in files.get("file", []):
            safe = "".join(c for c in fn if c.isalnum() or c in "._-") or "script.txt"
            p = os.path.join(UPLOADS_DIR, "%d_%s" % (int(time.time() * 1000), safe))
            with open(p, "wb") as fh:
                fh.write(data)
            prj["script_path"] = p
            if safe.lower().endswith(".docx"):
                try:
                    script_text, scenes = extract_docx(p)
                    title = _extract_title(script_text) or title
                except Exception as e:
                    self._send(500, json.dumps({"error": "docx 解析失败: %s" % e}))
                    return
            else:
                script_text = data.decode("utf-8", "ignore")
                title = _extract_title(script_text) or title
                scenes = parse_scenes_from_text(script_text) or []
            break

        prj["script_text"] = script_text
        if title:
            prj["title"] = title
        if scenes:
            prj["scenes"] = scenes
        ProjectStore.save(prj)
        self._send(200, json.dumps({
            "title": title, "script_text": script_text, "scenes": scenes
        }, ensure_ascii=False))

    def _plan(self, pid):
        mp = self._parse_multipart()
        fld = mp["fields"]
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        text = fld.get("text", "").strip()
        mode = fld.get("mode", prj.get("mode", "simple"))
        script_path = prj.get("script_path", "")
        script_text = prj.get("script_text", "")
        if not text and not script_text and not script_path:
            self._send(400, json.dumps({"error": "请提供主题/剧本"}))
            return
        prj["status"] = "planning"
        ProjectStore.save(prj)
        tid = _new_task(project_id=pid)
        th = threading.Thread(target=_start_plan, args=(tid, pid, text, mode, script_text, script_path), daemon=True)
        th.start()
        self._send(200, json.dumps({"task_id": tid}, ensure_ascii=False))

    def _render(self, pid):
        mp = self._parse_multipart()
        fld = mp["fields"]
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        try:
            scenes = json.loads(fld.get("scenes", "[]"))
        except Exception:
            scenes = []
        if not isinstance(scenes, list) or not scenes:
            self._send(400, json.dumps({"error": "缺少分镜数据"}))
            return
        ckpt = fld.get("ckpt", prj.get("ckpt", CKPT)) or CKPT
        animated = fld.get("animated", "0") == "1"
        use_ip = fld.get("use_ip", "0") == "1"
        title = prj.get("title", "漫剧")
        # 参考图转绝对路径
        ref_files = []
        for url in prj.get("refs", []):
            # /file?run=...&name=... 或 /uploads/...
            if url.startswith("/uploads/"):
                ref_files.append(os.path.join(BASE, url[1:]))
            elif url.startswith("/file?"):
                q = urllib.parse.parse_qs(url[6:])
                run = (q.get("run") or [""])[0]
                name = (q.get("name") or [""])[0]
                if run and name:
                    ref_files.append(os.path.join(OUTPUTS, run, name))
        prj["status"] = "rendering"
        prj["ckpt"] = ckpt
        prj["animated"] = animated
        prj["use_ip"] = use_ip
        ProjectStore.save(prj)
        tid = _new_task(project_id=pid)
        th = threading.Thread(target=_start_render, args=(tid, pid, title, scenes, ckpt, animated, use_ip, ref_files), daemon=True)
        th.start()
        self._send(200, json.dumps({"task_id": tid}))

    def _upload_refs(self, pid):
        mp = self._parse_multipart()
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        refs = prj.get("refs", [])
        for fn, data in mp["files"].get("images", []):
            safe = "".join(c for c in fn if c.isalnum() or c in "._-") or "ref.png"
            name = "%d_%s" % (int(time.time() * 1000), safe)
            p = os.path.join(UPLOADS_DIR, name)
            with open(p, "wb") as fh:
                fh.write(data)
            refs.append("/uploads/%s" % name)
        prj["refs"] = refs
        ProjectStore.save(prj)
        self._send(200, json.dumps({"refs": refs}, ensure_ascii=False))

    def _delete_ref(self, pid, idx):
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        refs = prj.get("refs", [])
        if 0 <= idx < len(refs):
            refs.pop(idx)
        prj["refs"] = refs
        ProjectStore.save(prj)
        self._send(200, json.dumps({"refs": refs}, ensure_ascii=False))

    def _upload_assets(self, pid):
        mp = self._parse_multipart()
        fld = mp["fields"]
        prj = ProjectStore.get(pid)
        if not prj:
            self._send(404, json.dumps({"error": "项目不存在"}))
            return
        asset_type = fld.get("type", "scenes")
        assets = prj.get("assets", {"characters": [], "scenes": []})
        if asset_type not in assets:
            asset_type = "scenes"
        for fn, data in mp["files"].get("images", []):
            safe = "".join(c for c in fn if c.isalnum() or c in "._-") or "asset.png"
            name = "%d_%s" % (int(time.time() * 1000), safe)
            p = os.path.join(UPLOADS_DIR, name)
            with open(p, "wb") as fh:
                fh.write(data)
            assets[asset_type].append({
                "name": safe.rsplit(".", 1)[0],
                "url": "/uploads/%s" % name,
                "prompt": "",
                "created_at": int(time.time() * 1000)
            })
        prj["assets"] = assets
        ProjectStore.save(prj)
        self._send(200, json.dumps({"assets": assets}, ensure_ascii=False))

    # ---------------- 文件服务 ----------------
    def _serve_file(self, query):
        q = urllib.parse.parse_qs(query)
        run = (q.get("run") or [""])[0]
        name = (q.get("name") or [""])[0]
        client = self.headers.get("User-Agent", "-")
        if not name or ".." in name or "/" in name or "\\" in name:
            logger.warning("[FILE] 400 bad name=%s run=%s ua=%s" % (name, run, client))
            self._send(400, json.dumps({"error": "非法路径"}))
            return
        if run:
            if ".." in run or "/" in run or "\\" in run:
                logger.warning("[FILE] 400 bad run=%s name=%s ua=%s" % (run, name, client))
                self._send(400, json.dumps({"error": "非法路径"}))
                return
            path = os.path.join(OUTPUTS, run, name)
        else:
            # 文生图 /file?name=t2i_xxx.png 直接落在 outputs/ 根目录
            path = os.path.join(OUTPUTS, name)
            if not os.path.isfile(path):
                path = os.path.join(UPLOADS_DIR, name)
            # 后端 upload-image 等端点以 server/ 为 BASE 写入 server/outputs/（或 server/.uploads/），
            # 与 web_app 的 BASE（项目根）不一致，兜底兼容这些路径。
            if not os.path.isfile(path):
                path = os.path.join(BASE, "server", "outputs", name)
            if not os.path.isfile(path):
                path = os.path.join(BASE, "server", ".uploads", name)
            # 参考图集（P1 M2 / 角色卡标准肖像 / IP-Adapter 输入）落盘于 server/outputs/references/，
            # 此前 /file 不搜索该子目录 → 参考图 404（界面「无图却显示512维」的根因之一）。补齐搜索。
            if not os.path.isfile(path):
                path = os.path.join(BASE, "server", "outputs", "references", name)
        if not os.path.isfile(path):
            logger.warning("[FILE] 404 name=%s run=%s tried=%s ua=%s" % (name, run, path, client))
            self._send(404, json.dumps({"error": "文件不存在"}))
            return

        # ---- 缩略图 ?thumb=<size> ----
        # 【2026-09-26 卡顿根因】本 handler 此前完全不认识 thumb 参数，把前端请求的
        # 「512px WebP 缩略图」原样回成原图（实测单张可达 8MB）。前端的历史网格、
        # 预览弹窗胶片条都已改走 thumb=512（一页 40 张从 201.6MB 降到 ~0.8MB），
        # 但请求打到这里被静默忽略 → 这就是「加了缩略图却依然一卡一卡」的真正原因。
        # 缓存文件名规则与 server/main.py 的 /file 完全一致（<size>_<去扩展名>.webp
        # 落 outputs/thumbs/），两侧共用同一份磁盘缓存，由
        # tests/unit/test_thumbnail.py::test_webapp_thumb_matches_main_cache_path 交叉校验。
        # 语义边界：不带 thumb 或 thumb 不在白名单时，行为与改动前逐字节一致。
        thumb = _thumb_size((q.get("thumb") or [""])[0])
        ctype_override = None  # 必须在 if 之前初始化：不带 thumb 时也要用到
        if thumb:
            src_size = os.path.getsize(path)
            tp = os.path.join(THUMB_DIR, "%d_%s.webp" % (
                thumb, os.path.splitext(os.path.basename(path))[0]))
            use_thumb = False
            try:
                # mtime 对齐才复用：原图被重画过后缩略图必须失效重建
                use_thumb = (os.path.isfile(tp)
                             and os.path.getmtime(tp) >= os.path.getmtime(path))
            except OSError as e:
                # CLOSE-02：不能静默吞 —— 判缓存失败就重建，并留痕
                logger.warning("[THUMB] stat_failed name=%s err=%s -> rebuild", name, e)
            if not use_thumb and src_size <= THUMB_MAX_SRC_BYTES:
                fut = _build_thumb_threaded(path, thumb, tp)
                try:
                    use_thumb = (fut.result() if fut is not None else None) is not None
                except Exception as e:
                    logger.warning("[THUMB] build_raised name=%s err=%s -> fallback original",
                                   name, e)
                    use_thumb = False
            if use_thumb:
                path = tp
                name = os.path.basename(tp)
                ctype_override = "image/webp"
            else:
                ctype_override = None

        ctype = ctype_override or (
                "video/mp4" if name.lower().endswith(".mp4") else (
                    "image/png" if name.lower().endswith(".png") else (
                        "image/jpeg" if name.lower().endswith((".jpg", ".jpeg"))
                        else "application/octet-stream")))
        size = os.path.getsize(path)
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            try:
                part = rng[6:].split(",")[0].strip()
                start_s, end_s = part.split("-")
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else size - 1
                end = min(end, size - 1)
                length = end - start + 1
                with open(path, "rb") as f:
                    f.seek(start)
                    chunk = f.read(length)
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(chunk)
                return
            except Exception:
                pass
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    # ---------------- SPA 静态服务 ----------------
    _CT = {
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".ico": "image/x-icon",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
        ".ttf": "font/ttf",
        ".map": "application/json",
    }

    def _serve_index(self):
        idx = os.path.join(FRONTEND_DIR, "index.html")
        if not os.path.isfile(idx):
            self._send(500, json.dumps({"error": "index.html 不存在, 请检查 frontend 目录"}))
            return
        with open(idx, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(data)

    # ---------------- 官方 updream 画布静态服务 ----------------
    def _serve_official_canvas(self, p):
        rel = p[len("/free-canvas/"):] if p != "/free-canvas" else ""
        if not rel:
            self._serve_official_file("index.html", rewrite_canvas_path=True)
            return
        if "." not in os.path.basename(rel):
            # SPA fallback：无扩展名路径回退 index.html，同样重写为 /canvas
            self._serve_official_file("index.html", rewrite_canvas_path=True)
            return
        self._serve_official_file(rel)

    def _serve_official_file(self, rel, rewrite_canvas_path=False):
        rel = rel.replace("\\", "/")
        if ".." in rel or rel.startswith("/"):
            self._send(400, json.dumps({"error": "非法路径"}))
            return
        fp = os.path.normpath(os.path.join(OFFICIAL_CANVAS_DIR, rel))
        base = os.path.normpath(OFFICIAL_CANVAS_DIR)
        if not fp.startswith(base) or not os.path.isfile(fp):
            # SPA fallback：无扩展名的路径回退 index.html
            if "." not in os.path.basename(rel):
                fp = os.path.join(OFFICIAL_CANVAS_DIR, "index.html")
            else:
                self._send(404, json.dumps({"error": "文件不存在"}))
                return
        ext = os.path.splitext(fp)[1].lower()
        ctype = self._CT.get(ext, "application/octet-stream")
        with open(fp, "rb") as f:
            data = f.read()
        if ext == ".html":
            # 本地演示环境：拦截一切第三方联网跳转（window.open / location.href / assign / replace），
            # 改为演示数据提示（官方 JS 零改动，web_app stub 注入，先于官方 JS 执行）。
            guard = (
                "<script>"
                "(()=>{"
                "var isLocal=function(u){"
                "if(typeof u!=='string'||!u)return true;"
                r"if(/^(#|\/|\.|blob:|data:|about:)/.test(u))return true;"
                "try{var h=new URL(u,location.origin);return h.origin===location.origin||h.hostname==='127.0.0.1'||h.hostname==='localhost'}catch(e){return true}};"
                "var tip=function(u){try{alert('演示数据：本地演示环境不跳转第三方链接（'+String(u).slice(0,100)+'）')}catch(e){}};"
                "var _open=window.open;window.open=function(url,t,f){if(!isLocal(url)){tip(url);return null}return _open.apply(window,arguments)};""document.addEventListener('click',function(e){var t=e.target;var a=t&&t.closest?t.closest('a'):null;if(a){var h=a.getAttribute('href')||'';if(!isLocal(h)){e.preventDefault();e.stopPropagation();tip(h)}}},true);"
                "try{"
                "var _d=Object.getOwnPropertyDescriptor(Location.prototype,'href');"
                "if(_d&&_d.set){Object.defineProperty(Location.prototype,'href',{configurable:true,enumerable:true,get:function(){return _d.get.call(this)},set:function(v){if(!isLocal(v)){tip(v);return}_d.set.call(this,v)}});"
                "var _a=Location.prototype.assign;Location.prototype.assign=function(u){if(!isLocal(u)){tip(u);return}return _a.call(this,u)};"
                "var _r=Location.prototype.replace;Location.prototype.replace=function(u){if(!isLocal(u)){tip(u);return}return _r.call(this,u)}}"
                "}catch(e){}}"
                ")();</script>"
            )
            if b"<head" in data:
                data = data.replace(b"<head>", b"<head>" + guard.encode('utf-8'), 1)
            elif b"<html" in data:
                data = data.replace(b"<html>", b"<html>" + guard.encode('utf-8'), 1)
            else:
                data = guard.encode('utf-8') + data
        if rewrite_canvas_path and ext == ".html":
            # 官方前端路由为 /canvas；8099 以 /free-canvas 提供服务时 React 会因
            # 路径不匹配跳回首页。在官方 JS 执行前把路径重写为 /canvas（stub 层注入，
            # 官方 JS 零改动）。
            inject = b'<script>history.replaceState(null, "", "/canvas" + location.search);</script>'
            if b"<head" in data:
                data = data.replace(b"<head>", b"<head>" + inject, 1)
            elif b"<html" in data:
                data = data.replace(b"<html>", b"<html>" + inject, 1)
            else:
                data = inject + data
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if ext == ".html":
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        else:
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel):
        rel = urllib.parse.unquote(rel)
        rel = rel.replace("\\", "/")
        if ".." in rel or rel.startswith("/"):
            self._send(400, json.dumps({"error": "非法路径"}))
            return
        fp = os.path.normpath(os.path.join(FRONTEND_DIR, rel))
        base = os.path.normpath(FRONTEND_DIR)
        if not fp.startswith(base) or not os.path.isfile(fp):
            self._send(404, json.dumps({"error": "文件不存在"}))
            return
        ext = os.path.splitext(fp)[1].lower()
        ctype = self._CT.get(ext, "application/octet-stream")
        try:
            with open(fp, "rb") as f:
                data = f.read()
        except Exception:
            self._send(404, json.dumps({"error": "文件不存在"}))
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _serve_uploads(self, rel):
        """服务用户上传的参考图/素材（.uploads/）。"""
        rel = rel.replace("\\", "/")
        if ".." in rel or rel.startswith("/"):
            self._send(400, json.dumps({"error": "非法路径"}))
            return
        fp = os.path.normpath(os.path.join(UPLOADS_DIR, rel))
        base = os.path.normpath(UPLOADS_DIR)
        if not fp.startswith(base) or not os.path.isfile(fp):
            self._send(404, json.dumps({"error": "文件不存在"}))
            return
        ext = os.path.splitext(fp)[1].lower()
        ctype = self._CT.get(ext, "application/octet-stream")
        try:
            with open(fp, "rb") as f:
                data = f.read()
        except Exception:
            self._send(404, json.dumps({"error": "文件不存在"}))
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=300")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _dify_run(self):
        """兼容旧版 Dify 入口。"""
        try:
            body = self._read_json()
            script = (body.get("script") or "").strip()
            mode = body.get("mode", "simple")
            if mode not in ("simple", "full"):
                mode = "simple"
            scenes_in = body.get("scenes")
            ckpt = body.get("ckpt") or CKPT
            animated = bool(body.get("animated", False))
            use_ip = bool(body.get("use_ip", False))
            title = body.get("title") or "漫剧"
            if isinstance(scenes_in, list) and scenes_in:
                scenes = scenes_in
            else:
                if not script:
                    self._send(400, json.dumps({"error": "请提供 script 或 scenes"}))
                    return
                title, scenes, meta = plan_script(script, mode, script, None)
            if not scenes:
                self._send(400, json.dumps({"error": "未生成分镜"}))
                return
            outdir = os.path.join(BASE, "outputs", "dify_%s" % time.strftime("%Y%m%d_%H%M%S"))
            render_video(title, scenes, outdir=outdir, ref_files=None,
                         ckpt=ckpt, animated=animated, use_ip=use_ip,
                         on_progress=lambda *a: None, on_start=None)
            final = os.path.join(outdir, "final.mp4")
            if not os.path.isfile(final):
                self._send(500, json.dumps({"error": "视频文件未生成"}))
                return
            video_url = "http://localhost:8099/file?run=%s&name=final.mp4" % os.path.basename(outdir)
            self._send(200, json.dumps({
                "title": title, "scenes": scenes,
                "video_url": video_url, "run_dir": os.path.basename(outdir)
            }, ensure_ascii=False))
        except Exception as e:
            self._send(500, json.dumps({"error": str(e)}))


def _workbuddy_ui_alive(timeout=0.6):
    """探测 WorkBuddy UI（8900）是否在监听。"""
    s = socket.socket(); s.settimeout(timeout)
    try:
        s.connect((WORKBUDDY_UI_HOST, WORKBUDDY_UI_PORT)); return True
    except Exception:
        return False
    finally:
        try: s.close()
        except Exception: pass


def _ensure_workbuddy_ui(wait=True, timeout=12.0):
    """确保 WorkBuddy UI 运行：未监听则拉起 workbuddy_ui/server.py（日志落 workbuddy_ui/logs）。"""
    if _workbuddy_ui_alive():
        return True
    if not os.path.isfile(WORKBUDDY_UI_SCRIPT):
        logger.warning(">> WorkBuddy UI 脚本缺失: %s" % WORKBUDDY_UI_SCRIPT)
        return False
    out_log = os.path.join(WORKBUDDY_UI_DIR, "logs", "srv_stdout.log")
    try:
        os.makedirs(os.path.dirname(out_log), exist_ok=True)
        with open(out_log, "ab") as _fh:
            subprocess.Popen([sys.executable, WORKBUDDY_UI_SCRIPT], cwd=WORKBUDDY_UI_DIR,
                             stdout=_fh, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        logger.info(">> WorkBuddy UI 已拉起 (127.0.0.1:%d)" % WORKBUDDY_UI_PORT)
    except Exception as e:
        logger.warning(">> WorkBuddy UI 拉起失败: %s" % e)
        return False
    if not wait:
        return True
    deadline = time.time() + max(1.0, timeout)
    while time.time() < deadline:
        if _workbuddy_ui_alive():
            return True
        time.sleep(0.3)
    return False


def _ensure_official_stub():
    """确保官方画布 stub（8765）运行：未监听则从 official_canvas/local_server.py 拉起。"""
    if not os.path.isfile(OFFICIAL_STUB_SCRIPT):
        logger.warning(">> 官方画布 stub 脚本缺失: %s" % OFFICIAL_STUB_SCRIPT)
        return
    s = socket.socket(); s.settimeout(1)
    try:
        s.connect((OFFICIAL_STUB_HOST, OFFICIAL_STUB_PORT)); s.close()
        logger.info(">> 官方画布 stub 已在运行 (127.0.0.1:%d)" % OFFICIAL_STUB_PORT)
        return
    except Exception:
        pass
    finally:
        try: s.close()
        except Exception: pass
    try:
        subprocess.Popen([sys.executable, OFFICIAL_STUB_SCRIPT], cwd=OFFICIAL_CANVAS_DIR,
                         creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(1.2)
        logger.info(">> 官方画布 stub 已拉起 (127.0.0.1:%d)" % OFFICIAL_STUB_PORT)
    except Exception as e:
        logger.warning(">> 官方画布 stub 拉起失败: %s" % e)


def _ensure_phone_console():
    """QQ 官方机器人生产控制台适配层（:8097）随 8099 启动自动拉起。

    /qq-official 用 iframe 嵌 8097；若适配服务没起来会显示错误页。
    这里沿用 _ensure_official_stub 的模式：探端口，不通就 Popen 拉起（独立进程，
    不随 8099 退出而退出）。脚本缺失时只告警，不影响主服务。
    """
    root = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(root, "server", "phone_console.py")
    port = 8097
    if not os.path.isfile(script):
        logger.warning(">> 手机控制台适配脚本缺失: %s" % script)
        return
    s = socket.socket(); s.settimeout(1)
    try:
        s.connect(("127.0.0.1", port)); s.close()
        logger.info(">> 手机控制台适配层已在运行 (127.0.0.1:%d)" % port)
        return
    except Exception:
        pass
    finally:
        try: s.close()
        except Exception: pass
    try:
        subprocess.Popen([sys.executable, script], cwd=root,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        time.sleep(1.5)
        logger.info(">> 手机控制台适配层已拉起 (127.0.0.1:%d, %s)" % (port, script))
    except Exception as e:
        logger.warning(">> 手机控制台适配层拉起失败: %s" % e)


def main():
    _ensure_official_stub()
    _ensure_phone_console()  # QQ 官方机器人控制台适配层（:8097），iframe 数据源
    _ensure_workbuddy_ui(wait=False)  # 创意工坊工作台 iframe（:8900），后台拉起不阻塞启动
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    logger.info(">> AI 漫剧工坊 v2 已启动: http://localhost:%d (logs -> %s)" % (PORT, _log_path))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        logger.info(">> 已停止")


if __name__ == "__main__":
    main()
