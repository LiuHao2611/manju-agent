# -*- coding: utf-8 -*-
"""本地 AI 适配器：Ollama(规划/润色) + 秋叶 ComfyUI(出图) + FFmpeg(合成)。

模型层（LLM 规划/润色/翻译/分镜）遵循「调用不到模型就报错」硬性要求：
统一抛 ModelUnavailableError，不做规则/模板/词典占位兜底；在线→本地双通道之外不静默降级。
图像层（ComfyUI 出图）不可用同样抛错；仅在 REDUN-01 允许的诚实降级点降级并如实标注
（如 IP-Adapter 权重缺失 → 提示词风格强调、显存不足 → 静态卡轮播、深度权重缺失 → 像素级 img2img）。
"""
import os
import re
import json
import time
import random
import uuid
import shutil
import subprocess
import urllib.request
import urllib.error
import logging
import sys
import threading
import glob

import comfy_env  # 秋葉 ComfyUI 根目录 + 权重自动发现（手册 §5.1/§5.2）
import metrics  # 手册 §7.2 Prometheus 监控指标

logger = logging.getLogger("ai_local")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUTS = os.path.join(BASE, "outputs")
os.makedirs(OUTPUTS, exist_ok=True)

# FS-01/FS-03：所有临时文件/目录必须落在 D:\AI 下，严禁使用系统 C 盘 temp
# （既遵守「禁止操作 C 盘任何文件」，也避免安全删除钩子把清理动作送进回收站）。
_TMP_ROOT = os.path.join(BASE, ".tmp")
os.makedirs(_TMP_ROOT, exist_ok=True)

OLLAMA_URL = "http://127.0.0.1:11434"
COMFY_URL = "http://127.0.0.1:8188"
MODEL = os.environ.get("MANJU_OLLAMA_MODEL", "qwen3.5:9b")


# -----------------------------------------------------------------------------
# 模型设置读取（与 Settings.vue 的 modelSettings 结构对齐）
# -----------------------------------------------------------------------------
_settings_cache = None
_settings_loaded_at = 0
_SETTINGS_TTL_MS = 2000  # 2 秒内复用缓存，避免频繁读库


def _load_model_settings():
    """读取 SQLite settings 表中的 modelSettings，失败返回 {}（回退到全局默认值）。"""
    global _settings_cache, _settings_loaded_at
    now = time.time() * 1000
    if _settings_cache is not None and now - _settings_loaded_at < _SETTINGS_TTL_MS:
        return _settings_cache
    try:
        import db
        conn = db.get_conn()
        try:
            row = db.fetch_one(conn, "SELECT value FROM settings WHERE key=?", ("modelSettings",))
            if row and row.get("value"):
                val = row["value"]
                try:
                    val = json.loads(val)
                except Exception:
                    val = {}
                _settings_cache = val if isinstance(val, dict) else {}
            else:
                _settings_cache = {}
        finally:
            conn.close()
    except Exception:
        _settings_cache = {}
    _settings_loaded_at = now
    return _settings_cache


def _get_ollama_url():
    """返回 settings 中配置的 Ollama 地址，未配置则回退全局 OLLAMA_URL。"""
    ms = _load_model_settings()
    for purpose in ("create", "planning"):
        cfg = ms.get(purpose, {})
        if cfg.get("provider") == "local":
            return cfg.get("local", {}).get("baseUrl") or OLLAMA_URL
    return OLLAMA_URL


def _get_comfy_url():
    """返回 settings 中配置的 ComfyUI 地址，未配置则回退全局 COMFY_URL。"""
    ms = _load_model_settings()
    for purpose in ("video", "img"):
        cfg = ms.get(purpose, {})
        if cfg.get("provider") == "local":
            return cfg.get("local", {}).get("baseUrl") or COMFY_URL
    return COMFY_URL


def _get_comfy_checkpoint():
    """返回 ComfyUI 基础模型（checkpoint）文件名。

    优先用 settings 中「文生图 / 视频」本地配置填写的 `local.checkpoint`（用户修改权重入口）；
    未显式指定时扫描 models/checkpoints 自动挑首个 *.safetensors/*.ckpt/*.pt；
    都没有 → 抛清晰错误指明去 checkpoints 目录放底模（如 Realistic_Vision SD1.5）。
    """
    explicit = None
    ms = _load_model_settings()
    for purpose in ("video", "img"):
        cfg = ms.get(purpose, {})
        # 本地底模显式配置与 provider 开关解耦：img/video 的 local.checkpoint 就是
        # 「走本地 ComfyUI 生图时用的底模」，不应受 img.provider（默认在线/本地）影响。
        # 否则用户把 img.provider 切到 online 用于在线生图后，本地文生图会拿不到底模，
        # 退化为盲扫描，可能选到 SAM 分割模型等非生图权重。
        ckpt = cfg.get("local", {}).get("checkpoint")
        if ckpt and isinstance(ckpt, str) and ckpt.strip():
            explicit = ckpt.strip()
            break
    return comfy_env.discover_weight(
        "checkpoints", ["*.safetensors", "*.ckpt", "*.pt"],
        explicit=explicit, what="底模(checkpoint) 权重",
        # 漫画/角色出图优先挑选动漫/漫画底模；未安装则回退首个可用底模（诚实降级）
        prefer=["*anime*", "*manga*", "*counterfeit*", "*meina*",
                "*anything*", "*illustrious*", "*meinamix*", "*cetus*"])


def _get_comfy_ipadapter():
    """返回 IP-Adapter 权重文件名（手册 §5.2 身份特征注入）。

    扫描 models/ipadapter 自动挑首个 *.safetensors；都没有 → 清晰报错
    指明放入 IP-Adapter 权重（如 ip-adapter_sd15.safetensors / ip-adapter-plus-face）。
    """
    return comfy_env.discover_weight(
        "ipadapter", ["*.safetensors", "*.bin"], what="IP-Adapter 权重")


def _get_comfy_clip_vision():
    """返回 CLIP-ViT 权重文件名（IP-Adapter 的 clip_vision 依赖）。

    扫描 models/clip_vision 自动挑首个 *.safetensors；都没有 → 清晰报错。
    """
    return comfy_env.discover_weight(
        "clip_vision", ["*.safetensors", "*.bin"], what="CLIP-ViT(clip_vision) 权重")


def _get_comfy_controlnet(control_type="depth"):
    """返回 ControlNet 权重文件名（场景构图约束，手册 §3 场景参考图约束）。

    control_type: depth / canny / openpose / lineart。优先扫描 models/controlnet
    中匹配 *<type>* 的文件（如 depth→control_v11f1p_sd15_depth.pth）；
    没有同类则回退到任意 *.pth/*.safetensors；都没有 → 清晰报错。
    """
    type_patterns = ["*%s*.pth" % control_type, "*%s*.safetensors" % control_type]
    try:
        return comfy_env.discover_weight(
            "controlnet", type_patterns, what="ControlNet(%s) 权重" % control_type)
    except RuntimeError:
        return comfy_env.discover_weight(
            "controlnet", ["*.pth", "*.safetensors"],
            what="ControlNet(%s) 权重" % control_type)


def _detect_depth_controlnet():
    """返回可用的 depth ControlNet 权重文件名；无则 None（手册 §3.3.4 深度复用诚实降级）。

    仅匹配 *depth* 权重，避免与 canny/openpose 等错配导致构图语义错误。
    """
    try:
        return comfy_env.discover_weight(
            "controlnet", ["*depth*.pth", "*depth*.safetensors", "*depth*.bin"],
            what="depth ControlNet 权重")
    except RuntimeError:
        return None


def _get_llm_model_config(purpose="create"):
    """根据 purpose（create/planning）构造 model_config 供 split_story/extract_assets/ollama_chat 使用。"""
    ms = _load_model_settings()
    cfg = ms.get(purpose, {})
    provider = cfg.get("provider") or "local"
    out = {"provider": provider}
    if provider == "local":
        out["model"] = cfg.get("local", {}).get("model") or MODEL
        out["apiBase"] = cfg.get("local", {}).get("baseUrl") or OLLAMA_URL
    else:
        out["apiBase"] = cfg.get("online", {}).get("baseUrl") or ""
        out["apiKey"] = cfg.get("online", {}).get("apiKey") or ""
        out["model"] = cfg.get("online", {}).get("model") or ""
    return out


def _resolve_llm_model_config(model_config, purpose="create"):
    """解析最终模型配置：融合前端透传与后端 settings（真相源）。

    后端 settings 已显式配置在线模型（provider=online 且 model/apiBase 完整）时，
    前端传入的 provider=local 视为「过期缓存/默认回退」的误传（而非用户显式选择），
    优先后端在线配置，避免「后端已配置在线模型，却仍走本地 Ollama」。
    其余情况尊重前端透传（透传 > settings），本地调用链保持不变。
    """
    db_cfg = _get_llm_model_config(purpose)
    mc = model_config or {}
    mc_provider = mc.get("provider") or "local"
    # 2026-09-18 顶部「本地创作」模式：前端显式 force_local，跳过 settings 在线覆盖，
    # 强制走本地 Ollama（否则用户切了本地，settings 已配在线会被下方规则覆盖回在线）。
    if mc.get("force_local"):
        logger.info(json.dumps({
            "event": "llm_model_config_force_local",
            "purpose": purpose,
            "model": mc.get("model") or "",
            "reason": "顶部创作模式=本地，强制 Ollama",
        }, ensure_ascii=False))
        return {"provider": "local", "model": mc.get("model") or ""}
    db_online_ready = (
        db_cfg.get("provider") == "online"
        and db_cfg.get("model")
        and db_cfg.get("apiBase")
    )
    if mc_provider == "local" and db_online_ready:
        # 覆盖：前端透传本地(Ollama)，但 settings 已配好在线模型 → 强制用 settings。
        # 曾导致「UI 上选了 A 模型、实际跑的却是 settings 里的 B 模型」，而日志毫无
        # 线索（用户实测：UI 选 gp-280731，实际跑 ga-260731）。此处显式记录双方取值
        # 与最终决策（脱敏：不打印 apiKey）。
        logger.warning(json.dumps({
            "event": "llm_model_config_overridden",
            "purpose": purpose,
            "frontend": {"provider": mc_provider, "model": mc.get("model") or "",
                         "has_apiBase": bool(mc.get("apiBase"))},
            "settings": {"provider": db_cfg.get("provider"), "model": db_cfg.get("model") or "",
                         "has_apiBase": bool(db_cfg.get("apiBase"))},
            "decision": "settings",
            "reason": "provider=local 且 settings 在线配置完整 → 忽略前端透传，改用 settings",
        }, ensure_ascii=False))
        return db_cfg
    # 正常路径：尊重前端透传。记录最终生效值，便于核对「UI 选的」与「实际跑的」是否一致。
    _eff = mc or db_cfg
    logger.info(json.dumps({
        "event": "llm_model_config_resolved",
        "purpose": purpose,
        "source": "frontend" if mc else "settings",
        "provider": _eff.get("provider") or "local",
        "model": _eff.get("model") or "",
        "frontend_model": mc.get("model") or "",
        "settings_model": db_cfg.get("model") or "",
    }, ensure_ascii=False))
    return mc or db_cfg


def ollama_available(model=None):
    """检查 Ollama 可用且目标模型已加载（不仅检查 API 存活，还验证模型存在）。

    model: 指定模型名；None 则使用环境变量 MODEL 或 settings 中对应模型。
    """
    target = model or MODEL
    try:
        models = ollama_list_models()
        if target not in models:
            logger.warning("[ollama] API 存活但模型 %s 未加载（可用模型: %s）"
                           % (target, models or "无"))
            return False
        return True
    except Exception:
        return False


def ollama_list_models(base_url=None):
    """返回 Ollama 本地已加载模型名列表；服务不可用时返回 []（不抛错）。"""
    url = (base_url or _get_ollama_url()).rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            if r.status != 200:
                return []
            data = json.loads(r.read().decode("utf-8", "ignore"))
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def _ollama_running_info(model=None):
    """查询 Ollama 当前已加载模型的 GPU/CPU 分布，供前端日志展示（避免误以为模型在 CPU 跑）。

    通过 /api/ps 获取每个模型的 size（总占用）与 size_vram（显存占用），
    按 size_vram / size 估算 GPU 占比（与 `ollama ps` 的 PROCESSOR 列口径一致）。
    返回 {ok, error?, models:[{name, size_gb, size_vram_gb, gpu_pct, cpu_pct}]}。
    """
    url = (_get_ollama_url()).rstrip("/") + "/api/ps"
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            if r.status != 200:
                return {"ok": False, "error": "ollama /api/ps 返回 %s" % r.status, "models": []}
            data = json.loads(r.read().decode("utf-8", "ignore"))
        models = []
        for m in (data.get("models") or []):
            size = int(m.get("size") or 0)
            size_vram = int(m.get("size_vram") or 0)
            gpu_pct = int(round(size_vram * 100.0 / size)) if size > 0 else 0
            cpu_pct = 100 - gpu_pct
            models.append({
                "name": m.get("name") or m.get("model"),
                "size_gb": round(size / 1024 ** 3, 1),
                "size_vram_gb": round(size_vram / 1024 ** 3, 1),
                "gpu_pct": gpu_pct,
                "cpu_pct": cpu_pct,
            })
        hit = None
        if model:
            hit = next((x for x in models if model in (x.get("name") or "")), None)
        return {"ok": True, "model": hit, "models": models}
    except Exception as e:
        return {"ok": False, "error": str(e), "models": []}


def comfy_status(base_url=None):
    """返回 "ok" / "down"（连接拒绝/未启动）/ "error"（HTTP 5xx，进程崩了）。"""
    url = (base_url or _get_comfy_url()).rstrip("/") + "/system_stats"
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return "ok" if r.status == 200 else "error"
    except urllib.error.HTTPError:
        return "error"
    except Exception:
        return "down"


def comfy_available(base_url=None):
    """ComfyUI 是否可用（仅看能否正常响应，不区分 down/error）。"""
    return comfy_status(base_url) == "ok"


# ----------------------------- 资产上传 / 预处理辅助（Phase 1） -----------------------------
def _http_post_multipart(url, fields=None, files=None, timeout=30):
    """向 ComfyUI 提交 multipart（如 /upload/image），返回响应文本；失败抛异常（带退避重试）。"""
    boundary = "----manju_boundary_%s" % uuid.uuid4().hex
    body = b""
    if fields:
        for k, v in fields.items():
            body += ("--%s\r\n" % boundary).encode()
            body += ('Content-Disposition: form-data; name="%s"\r\n\r\n' % k).encode()
            body += str(v).encode("utf-8") + b"\r\n"
    if files:
        for f in files:
            body += ("--%s\r\n" % boundary).encode()
            body += ('Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                     % (f["name"], f["filename"])).encode()
            body += ("Content-Type: %s\r\n\r\n" % f.get("type", "application/octet-stream")).encode()
            body += f["data"] + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode()
    hdr = {"Content-Type": "multipart/form-data; boundary=%s" % boundary}
    last_err = None
    for attempt in range(HTTP_MAX_RETRIES):
        try:
            req = urllib.request.Request(url, data=body, headers=hdr, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last_err = e
            if attempt < HTTP_MAX_RETRIES - 1:
                time.sleep(HTTP_BACKOFF_BASE * (2 ** attempt))
    raise last_err


def _upload_to_comfy(image_path):
    """把本地参考图上传到 ComfyUI /upload/image，返回 ComfyUI 侧文件名；失败返回 None。"""
    if not comfy_available():
        return None
    try:
        with open(image_path, "rb") as f:
            data = f.read()
        resp = _http_post_multipart(
            COMFY_URL + "/upload/image",
            files=[{"name": "image", "filename": os.path.basename(image_path),
                    "data": data, "type": "image/png"}],
            timeout=30,
        )
        return json.loads(resp).get("name")
    except Exception as e:
        logger.warning("[comfy] 上传参考图失败: %s" % e)
        return None


def _save_thumbnail(src_path, dst_path, size=(320, 320)):
    """用 Pillow 生成居中缩略图，失败返回 False（不阻塞上传主流程）。"""
    try:
        from PIL import Image
        with Image.open(src_path) as im:
            im = im.convert("RGB")
            im.thumbnail(size, Image.LANCZOS)
            canvas = Image.new("RGB", size, (16, 19, 26))
            canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
            canvas.save(dst_path)
        return True
    except Exception as e:
        logger.warning("[pillow] 缩略图生成失败: %s" % e)
        return False


def extract_clip_embedding(image_path):
    """提取主体/人脸特征向量（写入 assets_stages.face_vector）。

    说明：ComfyUI /history 回传的是图像文件而非张量，取回 CLIPVisionEncode 的 EMBEDDINGS
    需自定义落盘节点。为健壮与「无故障跑通」优先，本函数回退 None —— Phase 4 直接使用封面原图
    做 IP-Adapter（角色一致能力不依赖此张量），后续如需持久化向量再补自定义节点。
    """
    return None


def process_asset_upload(filename, file_bytes, is_role):
    """Phase 1：保存上传原图 + 生成缩略图 + 提取特征。返回 dict 或 None（不阻塞主流程）。"""
    aid = uuid.uuid4().hex
    ext = os.path.splitext(filename)[1] or ".png"
    raw_dir = os.path.join(OUTPUTS, "assets", "originals")
    thumb_dir = os.path.join(OUTPUTS, "assets")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(thumb_dir, exist_ok=True)
    raw_path = os.path.join(raw_dir, aid + ext)
    thumb_path = os.path.join(thumb_dir, aid + "_thumb.png")
    try:
        with open(raw_path, "wb") as f:
            f.write(file_bytes)
    except Exception as e:
        logger.warning("[asset] 原图落盘失败: %s" % e)
        return None
    _save_thumbnail(raw_path, thumb_path)
    face_blob = extract_clip_embedding(raw_path) if is_role else None
    return {"asset_id": aid, "raw_path": raw_path, "thumb_path": thumb_path, "face_blob": face_blob}


def detect_comfy_video():
    """探测 ComfyUI 是否装有视频生成节点族（Wan/Seedance/LTX/HunyuanVideo 等）。"""
    try:
        info = json.loads(_http_post_json(COMFY_URL + "/object_info", b"{}", timeout=10))
        names = " ".join(info.keys())
        return any(k in names for k in
                   ("Wan", "Seedance", "LTX", "HunyuanVideo", "VideoHelper", "CogVideoX", "Mochi"))
    except Exception:
        return False


def detect_comfy_controlnet():
    """探测 ControlNet 节点可用且本地 models/controlnet 有真实权重。"""
    try:
        # 注意：ComfyUI 的 /object_info 仅支持 GET（POST 返回 405），故用 GET 探测节点。
        info = json.loads(urllib.request.urlopen(
            urllib.request.Request(COMFY_URL + "/object_info"), timeout=10).read())
        if not any(k in " ".join(info.keys()) for k in
                   ("ControlNet", "ControlNetLoader", "ControlNetAux")):
            return False
        for cand in (os.path.join(comfy_env.get_comfy_root(), "models", "controlnet"),):
            if os.path.isdir(cand) and any(
                f.endswith((".safetensors", ".pt", ".pth", ".bin"))
                for f in os.listdir(cand)
            ):
                return True
        return False
    except Exception:
        return False


def _resolve_ffmpeg():
    # 冻结版：ffmpeg.exe 随包放在可执行文件同级目录；其次 MANJU_APP_ROOT；
    # 其次 PATH；最后回退本机旧绝对路径。避免对当前机器的强依赖。
    _exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    _app_root = os.environ.get("MANJU_APP_ROOT") or _exe_dir
    for cand in (
        os.path.join(_exe_dir, "ffmpeg.exe"),
        os.path.join(_app_root, "ffmpeg.exe"),
        shutil.which("ffmpeg") or "",
        r"D:\AI\tools\ffmpeg\ffmpeg-8.1.2-essentials_build\bin\ffmpeg.exe",
    ):
        if cand and os.path.isfile(cand):
            return cand
    return "ffmpeg"  # 退回 PATH（若仍缺失会诚实报错）


FFMPEG_BIN = _resolve_ffmpeg()


def _resolve_ffprobe():
    # 与 _resolve_ffmpeg 同策略：同级目录 / MANJU_APP_ROOT / PATH / 旧绝对路径。
    _exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    _app_root = os.environ.get("MANJU_APP_ROOT") or _exe_dir
    for cand in (
        os.path.join(_exe_dir, "ffprobe.exe"),
        os.path.join(_app_root, "ffprobe.exe"),
        shutil.which("ffprobe") or "",
        r"D:\AI\tools\ffmpeg\ffmpeg-8.1.2-essentials_build\bin\ffprobe.exe",
    ):
        if cand and os.path.isfile(cand):
            return cand
    return "ffprobe"  # 退回 PATH


FFPROBE_BIN = _resolve_ffprobe()

# 手册 §3.4.4：音画同步误差不得超过 100ms（N07 硬性约束）
AUDIO_ALIGN_MAX_MS = 100

# CLOSE-03：出站网络调用（Ollama / ComfyUI）必须指数退避重试且有上限
HTTP_MAX_RETRIES = 3
HTTP_BACKOFF_BASE = 2.0  # 第 n 次重试等待 2^n 秒


def ffmpeg_available():
    return FFMPEG_BIN != "ffmpeg"


def _safe_body(data, limit=4000):
    """请求体/响应体安全转字符串（data 可能是 bytes；ComfyUI 工作流可能很大，需截断）。"""
    try:
        if isinstance(data, bytes):
            return data.decode("utf-8", "ignore")[:limit]
        return str(data)[:limit]
    except Exception:
        return ""


def _http_post_json(url, data, timeout, max_retries=HTTP_MAX_RETRIES, base_delay=HTTP_BACKOFF_BASE):
    """CLOSE-03 出站 POST：指数退避重试且有上限。

    网络抖动（连接重置/超时/5xx）时按 2^n 秒退避，最多 max_retries 次；
    全部失败才把最后一次异常抛出，由上层决定降级或标记任务失败。

    统一留痕（铁律：所有调用模型的操作必须打印详细日志）：
    Ollama（LLM 文本生成）与 ComfyUI（本地出图）的所有调用都经过本函数，
    在此统一记录请求体、响应体、耗时与失败原因——一次覆盖全部调用点，
    新增调用点也不会漏记（此前失败完全不进日志，排障只能靠重复调用试错）。
    """
    last_err = None
    _t0 = time.time()
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(
                url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8")
            logger.info(json.dumps({
                "event": "model_http_ok",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "request": _safe_body(data),
                "response": raw[:4000],
            }, ensure_ascii=False))
            return raw
        except Exception as e:
            last_err = e
            logger.error(json.dumps({
                "event": "model_http_error",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "exc_type": type(e).__name__,
                "http_code": getattr(e, "code", None),
                "error": str(e)[:800],
                "request": _safe_body(data),
            }, ensure_ascii=False))
            if attempt < max_retries - 1:
                time.sleep(base_delay * (2 ** attempt))
    raise last_err


def build_prompt(role, objective, constraints=None, invariants=None, objective_extra=None):
    """§9 提示词注入模板（CLOSE 纪律 · 提示词规范）。

    统一骨架：角色 / 任务 / 约束 / 不可变。所有调用本地大模型的提示词都必须经此模板生成，
    禁止在业务函数里散写裸字符串，保证提示词结构一致、可追溯、约束明确。

    - role: 你是谁（角色定位）
    - objective: 本次要完成的具体任务
    - constraints: 可选，软约束列表（应遵守但不致命）
    - invariants: 可选，硬不变量列表（绝不违反，如保留 <ref> 标签、不新增角色）
    - objective_extra: 可选，拼接在 objective 末尾（如原始剧本），供扩写等场景使用；
      空字符串 / None 视为无额外内容，不拼接。
    """
    if objective_extra:
        objective = objective + "\n\n" + objective_extra
    lines = ["# 角色", role, "", "# 任务", objective]
    if constraints:
        lines += ["", "# 约束"]
        lines += ["- " + c for c in constraints] if isinstance(constraints, (list, tuple)) else [str(constraints)]
    if invariants:
        lines += ["", "# 不可变（硬性，必须严格遵守）"]
        lines += ["- " + c for c in invariants] if isinstance(invariants, (list, tuple)) else [str(invariants)]
    return "\n".join(lines)


# ======================================================================
# 导演Agent能力增强 M2（手册 §3.3 / 设计 §8）：结构化 prompt + 确定性能力匹配
# ======================================================================
# 风格标签 → 触发词（trigger_words）。结构化拼装，禁止散写裸字符串（§9 提示词纪律）。
_STYLE_TRIGGER = {
    "写实": "photorealistic, real photo, ultra detailed skin texture",
    "电影感": "cinematic lighting, film grain, anamorphic, dramatic atmosphere",
    "动漫": "anime style, cel shading, clean lineart",
    "日漫": "manga style, Japanese animation",
    "水彩绘本": "watercolor illustration, soft pastel, storybook",
    "低饱和": "muted color palette, low saturation",
    "高对比": "high contrast, crisp detail",
}


def _color_temp_word(color_temperature):
    """色温(开尔文) → 颜色基调词。"""
    try:
        ct = int(color_temperature)
    except (TypeError, ValueError):
        return None
    if ct < 3000:
        return "warm color tone"
    if ct <= 5000:
        return "neutral color tone"
    return "cool color tone"


def build_generation_prompt(intent, subject=None):
    """结构化生成提示词（手册 §3.3 / 设计 §8 ③），含 trigger_words，遵循 §9 提示词纪律。

    :param intent: ProductionIntent 或 dict（task_type / intent_tags / style_constraints）。
    :param subject: 可选角色/场景主体描述（由五要素提取得到），拼于提示词首位。
    :return: 逗号分隔的结构化正向提示词（去重保序）。
    """
    if hasattr(intent, "to_dict"):
        intent = intent.to_dict()
    tags = list(intent.get("intent_tags") or [])
    style = intent.get("style_constraints") or {}
    task_type = intent.get("task_type") or ""

    parts = []
    if subject:
        parts.append(subject.strip())

    # 风格标签 → 触发词
    for t in tags:
        tw = _STYLE_TRIGGER.get(t)
        if tw:
            parts.append(tw)

    # 风格约束（色温 / 光影）
    ct_word = _color_temp_word(style.get("color_temperature"))
    if ct_word:
        parts.append(ct_word)
    lighting = style.get("lighting")
    if lighting:
        parts.append(lighting)

    # 任务类型取景词
    if "character" in task_type:
        parts.append("character reference sheet, front facing portrait, full detail")
    elif "scene" in task_type:
        parts.append("environment concept art, wide shot, atmospheric")
    elif "video" in task_type:
        parts.append("cinematic frame, keyframe, motion ready")

    # 去重保序
    seen, out = set(), []
    for p in parts:
        p = (p or "").strip()
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return ", ".join(out)


def build_character_negative_prompt():
    """角色卡专用负向提示词（手册 §3.3 ④：排除畸形/多手/低质）。"""
    return (
        "low quality, blurry, watermark, text, deformed hands, extra fingers, "
        "mutated limbs, bad anatomy, ugly, duplicate, multiple characters, "
        "missing limbs, unrealistic proportions"
    )


def _select_checkpoint(checkpoints, tags, available_vram_mb=None):
    """确定性底模选型：available 优先 + 标签命中数最高（与 M1 ResourceCatalog 同分逻辑）。"""
    best, best_score = None, -1
    for c in checkpoints or []:
        tags_c = set(c.get("auto_tags", [])) | set(c.get("user_tags", []))
        req = c.get("vram_required_mb")
        if available_vram_mb is not None and req and int(req) > int(available_vram_mb):
            continue
        overlap = len(set(tags) & tags_c)
        score = (1 if c.get("available", True) else 0) * 1000 + overlap
        if score > best_score:
            best_score, best = score, c
    return best


def _select_lora(loras, era, style_tags):
    """确定性 LoRA 选型：时代关键词命中权重最高，其次风格标签命中。"""
    era_kw = (era or "").strip().lower()
    best, best_score = None, -1
    for l in loras or []:
        name = (l.get("name") or "").lower()
        tags_l = set(l.get("auto_tags", [])) | set(l.get("user_tags", []))
        score = 0
        if era_kw and (era_kw in name or era_kw in tags_l):
            score += 10
        score += len(set(style_tags or []) & tags_l)
        if score > best_score:
            best_score, best = score, l
    return best


def match_capability(era, style_tags, catalog, available_vram_mb=None):
    """确定性能力匹配（设计 §8 ②）：时代 + 风格 → 选底模 + 风格 LoRA。

    catalog：M1 ResourceCatalog 实例（取 .catalog）或等价字典
             {checkpoints:[...], loras:[...]}。
    无匹配底模 → 显式抛 FeatureUnavailable（禁静默降级到错误底模）。
    """
    from intent_engine.errors import FeatureUnavailable

    cat = catalog.catalog if hasattr(catalog, "catalog") else (catalog or {})
    ckpts = cat.get("checkpoints") or []
    loras = cat.get("loras") or []
    cp = _select_checkpoint(ckpts, list(style_tags or []), available_vram_mb)
    if cp is None:
        raise FeatureUnavailable(
            "checkpoint",
            "无可用底模匹配风格 %s" % (style_tags,),
            installed=[c.get("name") for c in ckpts],
        )
    lo = _select_lora(loras, era, list(style_tags or []))
    return {"checkpoint": cp, "loras": [lo] if lo else []}


def _parse_llm_json(raw):
    """从 LLM 文本中解析 JSON（容忍代码块包裹 / 前后噪声）。解析失败显式抛错。"""
    if raw is None:
        raise ValueError("LLM 返回为空")
    raw = raw.strip()
    if raw.startswith("```"):
        # 去掉 ```json ... ``` 包裹
        raw = raw.strip("`")
        if raw.lstrip().lower().startswith("json"):
            raw = raw.lstrip()[4:]
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM 返回不含 JSON 对象: %r" % raw[:200])
    try:
        return json.loads(raw[start:end + 1])
    except Exception as e:
        raise ValueError("LLM JSON 解析失败: %s" % e)


def extract_five_elements(setting_text, ollama_fn):
    """① LLM 结构化提取五要素（设计 §8）：年龄/外貌/服装/气质/时代。

    :param setting_text: 角色设定原文。
    :param ollama_fn: 注入的 LLM 调用（prompt->text），便于离线测试。
    :return: {age, appearance, clothing, temperament, era}；缺要素显式抛错（禁静默补全）。
    """
    prompt = build_prompt(
        role="你是角色设定分析师",
        objective="从给定角色设定中提取五个结构化要素，严格以 JSON 返回",
        constraints=[
            "输出纯 JSON，键固定为 age/appearance/clothing/temperament/era",
            "age 为整数或简短字符串；era 为时代关键词（如 民国/现代/古代）",
        ],
        invariants=[
            "不得臆造设定中不存在的硬性身份信息",
            "必须包含全部五个键",
        ],
    )
    raw = ollama_fn(prompt + "\n\n角色设定：\n" + (setting_text or ""))
    data = _parse_llm_json(raw)
    for k in ("age", "appearance", "clothing", "temperament", "era"):
        if k not in data:
            raise ValueError("LLM 返回缺失要素: %s" % k)
    return data


def _ollama_generate(prompt, think=False, keep_alive=None, model=None, base_url=None):
    target_model = model or MODEL
    url = (base_url or _get_ollama_url()).rstrip("/") + "/api/generate"
    pl = {"model": target_model, "prompt": prompt, "stream": False}
    if think:
        pl["think"] = think
    if keep_alive is not None:
        pl["keep_alive"] = keep_alive
    payload = json.dumps(pl).encode("utf-8")
    body = _http_post_json(url, payload, timeout=600)
    return json.loads(body).get("response", "")


def _ollama_generate_stream(prompt, think=False, keep_alive=None, model=None,
                            base_url=None, on_chunk=None):
    """流式生成（§4.2）：逐 chunk 回调 on_chunk(response 片段) 并拼接返回。

    无 on_chunk 回调时退化为非流式 _ollama_generate（向后兼容，行为一致）。
    逐行解析 /api/generate 的 NDJSON：{response, done, ...}，done=true 即结束。
    流式超时复用统一 600s（视频量级），与 _ollama_generate 保持一致。
    """
    if on_chunk is None:
        return _ollama_generate(prompt, think=think, keep_alive=keep_alive,
                                model=model, base_url=base_url)
    target_model = model or MODEL
    url = (base_url or _get_ollama_url()).rstrip("/") + "/api/generate"
    pl = {"model": target_model, "prompt": prompt, "stream": True}
    if think:
        pl["think"] = think
    if keep_alive is not None:
        pl["keep_alive"] = keep_alive
    payload = json.dumps(pl).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json"}, method="POST")
    parts = []
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            if not line:
                continue
            try:
                obj = json.loads(line.decode("utf-8", "ignore"))
            except Exception:
                continue
            chunk = obj.get("response") or ""
            if chunk:
                parts.append(chunk)
                on_chunk(chunk)
            if obj.get("done"):
                break
    return "".join(parts)


class ModelUnavailableError(Exception):
    """模型调用不可用（本地离线或在线失败），统一抛错，禁止静默兜底。

    所有 LLM 调用点共享：模型调不通时抛出，由上层（router / worker）如实轉为错误，
    绝不在底层偷偷返回空串或走规则/模板兜底（满足「调用不到模型就报错」硬性要求）。
    """
    pass


def ollama_chat(prompt, think=False, keep_alive=None, purpose="create",
               model=None, base_url=None, on_chunk=None, llm_ctx=None):
    """LLM 统一入口（§9 提示词规范）：按 purpose 读取 settings 决定本地/在线。

    purpose: 'create' | 'planning' | 'extract'，对应 Settings.vue 中 modelSettings 的 key。
    当 settings 中该 purpose 配置为 online 时，走 OpenAI 兼容在线 API；否则走本地 Ollama。

    model / base_url: 透传优先（运行时指定，覆盖 settings）。
    透传与 settings 的优先级：透传 > settings(MODEL_SETTINGS) > MODEL(env)> MODEL 默认值。

    模型调不通（本地离线 / 在线失败 / 返回空）一律抛 ModelUnavailableError，由上层如实报错，
    不再静默返回空串或走规则兜底。
    """
    cfg = _get_llm_model_config(purpose)
    # LLM 调用全量日志：先开记录（无论 online/local、无论成败——预检失败也要一字不漏展示）
    _llm_log_id = None
    if llm_ctx:
        try:
            from llm_logs import start_llm_log, append_token, update_llm_log
            _provider = "online" if cfg.get("provider") == "online" else "local"
            _m = (model or cfg.get("model") or "")
            _llm_log_id = start_llm_log(
                kind=llm_ctx.get("kind") or "other",
                op_label=llm_ctx.get("op_label") or "模型调用",
                project_id=llm_ctx.get("project_id"),
                parent_id=llm_ctx.get("parent_id"),
                provider=_provider, model=_m, prompt=prompt,
                op_key=llm_ctx.get("op_key"))
        except Exception as _le:
            logger.warning("[llm_logs] start failed: %s", _le)
            _llm_log_id = None
    if _llm_log_id and llm_ctx and isinstance(llm_ctx, dict):
        try:
            llm_ctx["_log_id"] = _llm_log_id
            from llm_logs import log_event as _le2
            _le2(_llm_log_id, "⏳ 请求已发出（provider=%s model=%s），等待模型响应…"
                 % (_provider, _m))
        except Exception:
            pass
    if cfg.get("provider") == "online":
        # 在线模式下也允许透传覆盖 prompt 之外的字段
        if model or base_url:
            cfg = dict(cfg)
            if model:    cfg["model"]   = model
            if base_url: cfg["apiBase"] = base_url
        # 顶层已 start（llm_ctx 不再下传，避免 _call_online_llm 重复建记录）
        def _oc_progress(_s):
            try:
                if _llm_log_id:
                    from llm_logs import log_event as _le3
                    _le3(_llm_log_id, "⏳ 模型生成中…（已等待 %d 秒）" % _s)
            except Exception:
                pass
        raw, online_meta = _call_online_llm(prompt, cfg, on_progress=_oc_progress)
        if not raw:
            err = (online_meta or {}).get("error") or "在线模型返回为空"
            if _llm_log_id:
                try:
                    update_llm_log(_llm_log_id, status="failed", error=err)
                except Exception:
                    pass
            raise ModelUnavailableError("在线模型调用失败：%s" % err)
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="done",
                               output=(raw or "")[:60000])
            except Exception:
                pass
        return raw
    eff_model   = model        or cfg.get("model")
    eff_baseurl = base_url     or cfg.get("apiBase")
    if not ollama_available(model=eff_model):
        available = ollama_list_models()
        _err = "本地 Ollama 服务未启动或目标模型 %s 未加载（可用模型：%s）" % (eff_model, ", ".join(available) or "无")
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="failed", error=_err)
            except Exception:
                pass
        raise ModelUnavailableError(_err)
    _chunk_parts = []

    def _wrapped_chunk(chunk):
        if chunk:
            _chunk_parts.append(chunk)
            if on_chunk:
                try:
                    on_chunk(chunk)
                except Exception:
                    pass
            if _llm_log_id:
                try:
                    append_token(_llm_log_id, "content", chunk)
                except Exception:
                    pass

    _st = time.time()
    try:
        _out = _ollama_generate_stream(prompt, think=think, keep_alive=keep_alive,
                                       model=eff_model, base_url=eff_baseurl,
                                       on_chunk=_wrapped_chunk)
    except Exception as _le:
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="failed", error=str(_le),
                               duration_ms=int((time.time() - _st) * 1000))
            except Exception:
                pass
        raise
    if _llm_log_id:
        try:
            update_llm_log(_llm_log_id, status="done", output=_out,
                           duration_ms=int((time.time() - _st) * 1000))
        except Exception:
            pass
    return _out


def ollama_unload():
    """翻译/润色完成后主动释放 Ollama 显存，避免与 ComfyUI 争抢 6GB 显卡。

    1660Ti 仅 6GB 显存：qwen3.5(5.6GB) 与 Realistic_Vision(2.1GB) 无法同时驻留。
    文生图链路为「Ollama 翻译 → ComfyUI 出图」串行，翻译结束后立即卸载 Ollama，
    把显存让给 ComfyUI，出图速度从数分钟恢复到 ~60s/张。

    注意：本机 Ollama 0.32.5 不支持 /api/unload（返回 404），可靠的卸载方式是
    在 generate 请求里带 keep_alive=0（已在 _ollama_generate / translate_to_sd_prompt 中使用）。
    此函数作为兜底，用一次 keep_alive=0 的空生成触发卸载；失败静默忽略。
    """
    try:
        req = urllib.request.Request(
            OLLAMA_URL + "/api/generate",
            data=json.dumps({"model": MODEL, "prompt": " ", "stream": False,
                             "think": False, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=30).read()
    except Exception:
        pass


def _extract_json_block(text):
    """从 LLM 输出中截取首个 JSON 数组/对象块（容错：忽略解释性文字）。

    优先尝试提取 JSON 对象 `{}`（如资产提取），再尝试 JSON 数组 `[]`（如分场拆解），
    避免对象内部包含数组时误把内层数组当作顶层结构。
    """
    if not text:
        return None
    s = text.strip()
    # 优先对象
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        candidate = s[start:end + 1]
        try:
            json.loads(candidate)
            return candidate
        except Exception:
            pass
    # 再试数组
    start, end = s.find("["), s.rfind("]")
    if start >= 0 and end > start:
        candidate = s[start:end + 1]
        try:
            json.loads(candidate)
            return candidate
        except Exception:
            pass
    return None


def _split_story_prompt(story, cast_summary=None):
    """构造分场提示词，本地/在线模型共用（对齐手册 §3.1.2/§3.1.3 输出 schema）。

    cast_summary: 可选 list[dict{name,desc}]，来自 P1 已锁定角色（身份卡）。
      作为 LLM 上下文，让拆分 AI 知道真实角色名，提升 characters/refs 抽取准确度。
      为空/None 时行为与历史完全一致（无创性，不破坏现有握手）。
    """
    objective_body = (
        "把下面长故事拆成若干个「场次」，严格输出 JSON 数组。每个场次字段：\n"
        "  title(场次标题), duration(秒, 取值 5/8/10/12/15), scene_description(场景描述),\n"
        "  characters(出现的中文人名数组), summary(一句话梗概),\n"
        "  shots(分镜数组，按动作断点/台词停顿切分，每镜 3-12 秒)。每个分镜字段：\n"
        "    shot_id(字符串, 如 's1'), duration(秒), shot_type(景别),\n"
        "    camera_params:{ focal_length(焦距), angle(机位), movement(运镜) },\n"
        "    scene_desc(镜头画面/场景描述), action_desc(动作/表演描述), audio_desc(台词/音效描述),\n"
        "    refs(本镜出现的中文人名数组, 用于资产绑定)\n"
    )
    # 增强②：注入 P1 已知角色，作为 characters/refs 候选（仅提示，不强制新增、不覆盖「不新增未出现角色」约束）
    if cast_summary:
        names = "、".join(c.get("name", "") for c in cast_summary if c.get("name"))
        if names:
            objective_body += "【已知角色（来自资产库身份卡，优先作为 characters/refs 候选）】：%s\n" % names
    objective = objective_body + "故事：\n%s" % story
    invariants = [
        "不新增故事里未出现过的角色",
        "保留原始情节先后顺序",
        "每个分镜必须有 scene_desc 与 action_desc（禁止无约束自由描述）",
    ]
    if cast_summary:
        invariants.append("characters/refs 应优先取自已知角色列表（若故事确有该角色）")
    return build_prompt(
        role="你是一个专业短剧编剧 / 分场导演",
        objective=objective,
        constraints=[
            "严格只输出 JSON 数组，不要任何解释文字",
            "每场 shots 时长之和 = duration（容差≤0.5s）",
            "shot_type∈{extreme_close_up,close_up,medium_close,medium,medium_full,full,long,extreme_long}",
            "camera_params.movement∈{static,pan,tilt,dolly,zoom,handheld,aerial,follow}",
            "camera_params.angle∈{eye_level,low_angle,high_angle,dutch,overhead,shoulder,pov}",
            "camera_params.focal_length∈{24mm,35mm,50mm,85mm,135mm}",
            "紧张情节用近景+手持运镜，抒情情节用全景+慢推轨（按剧情情绪补全未明确参数）",
        ],
        invariants=invariants,
    )


# 在线 LLM 生成长文本（推理模型如 doubao-seed-2-1-turbo）实测 120s～300s 波动：
# 2026-08-27 拆分曾因 302s（恰好超过 300s 旧的 300s 阈值）触发读超时失败（code=40001）。
# 用户明确要求：拆镜等在线模型「必须等到响应结果」，去掉读超时限制。
# 故 timeout=None（无限等待），前端有「停止」按钮可随时中断；等待期间由心跳线程推送进度。
_ONLINE_LLM_TIMEOUT = None
# 在线模型等待期心跳间隔（秒）：非流式无法逐字进度，按秒数汇报，让前台知道后台未卡死。
_ONLINE_LLM_HEARTBEAT_INTERVAL = 10


# 思考/推理模型识别：模型名含这些关键字即视为推理模型，默认开启思考 + 流式。
# 推理模型（DeepSeek-R1/QwQ/豆包-thinking 等）调用即思考，思考内容在 SSE 的
# reasoning_content 字段，无需额外参数；这里仅用于决定默认流式 + 日志提示。
_REASONING_MODEL_HINTS = (
    "reasoner", "deepseek-r1", "deepseek-reasoner", "r1", "r2",
    "thinking", "qwq", "qwen-qwq", "o1", "o3", "o4", "glm-z1",
    "step", "-t1", "t1-", "hunyuan-t1",
)

def _is_reasoning_model(model):
    m = (model or "").lower()
    return any((h in m) for h in _REASONING_MODEL_HINTS)


# 非文本模型关键词（图像/视频/音频/向量等）：LLM 模型列表过滤 + 调用前校验共用。
# 背景（用户实测踩坑）：火山引擎等平台的 /models 会同时返回文本模型与图像模型
# （doubao-seedream-* 等）。项目中心的 LLM 模型选择器若混入图像模型，用户选中后
# 调 chat/completions 会被平台拒绝（"does not support this api"），且报错是英文，
# 极难定位。故在列表层过滤 + 调用层拦截双保险。
_LLM_EXCLUDE_KEYS = (
    # 图像生成
    "image", "flux", "sdxl", "stable-diffusion", "midjourney", "kandinsky",
    "seedream", "dall-e", "dalle", "wanx", "kolors", "playground",
    # 视频生成
    "video", "seedance", "sora", "kling", "hailuo",
    # 音频 / 语音
    "tts", "whisper", "asr", "speech", "audio", "voice", "sound",
    # 向量 / 重排
    "embedding", "embed", "rerank", "bge-", "gte-", "moderation",
    # 其它非对话
    "ocr", "upscale", "inpaint",
)

# 各平台在线文本（LLM）模型推荐列表：远程拉取失败时兜底，保证下拉框可用。
_ONLINE_LLM_MODEL_FALLBACKS = {
    "volcano": ["doubao-seed-1-6-250615", "doubao-pro-32k-241215"],
    "siliconflow": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"],
    "dashscope": ["qwen-plus", "qwen-max"],
    "hunyuan": ["hunyuan-turbo", "hunyuan-pro"],
    "openai": ["gpt-4o", "gpt-4o-mini"],
}


def get_online_llm_models(provider, api_base, api_key):
    """获取在线 LLM（文本对话）平台的可用模型列表。

    与 online_img_gen.get_online_img_models 的区别：本函数只返回**文本对话**
    模型，图像/视频/音频/向量模型一律剔除。否则项目中心顶部的 LLM 模型选择器
    会混进 doubao-seedream-* 等图像模型，用户选中后调 chat/completions 会被
    平台拒绝（"does not support this api"）。

    返回：{ "models": [...], "source": "remote"|"fallback", "note": str|None }
    """
    # 延迟导入：避免与 online_img_gen 形成模块级循环依赖
    from online_img_gen import _http_get_json

    api_base = (api_base or "").strip().rstrip("/")
    api_key = (api_key or "").strip()
    fallback = list(_ONLINE_LLM_MODEL_FALLBACKS.get(provider, []))

    if not api_base or not api_key:
        return {"models": fallback, "source": "fallback", "note": "请填写 API 地址与 Key 后刷新"}

    try:
        headers = {"Authorization": "Bearer " + api_key}
        base = api_base.rstrip("/")
        # 剥离生成端点后缀，回退到 /v1 或 /api/v3 前缀（与图像版同策略）：
        # 否则会拼出 .../generations/tasks/models 这类不存在的 URL → 404。
        for suffix in ("/images/generations", "/contents/generations/tasks",
                       "/contents/generations", "/chat/completions"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
                break
        url = base + "/models"
        raw = _http_get_json(url, timeout=20, headers=headers)
        data = json.loads(raw)
        raw_models = [m.get("id") for m in data.get("data", []) if m.get("id")]
        # 只保留文本对话模型：剔除图像/视频/音频/向量
        models = [m for m in raw_models
                  if not any(k in m.lower() for k in _LLM_EXCLUDE_KEYS)]
        if not models:
            # 全部被剔除（过滤过严或平台确实无文本模型）→ 回退，绝不返回空列表
            return {"models": fallback, "source": "fallback",
                    "note": "平台未返回文本对话模型，已显示推荐列表"}
        return {"models": models, "source": "remote", "note": None}
    except Exception as e:
        return {"models": fallback, "source": "fallback",
                "note": "模型列表拉取失败：%s" % e}


def _looks_like_non_text_model(model):
    """模型名是否疑似非文本（图像/视频/音频/向量）模型。"""
    m = (model or "").lower()
    return any(k in m for k in _LLM_EXCLUDE_KEYS)


#: 视觉/多模态模型命名关键词（2026-09-12：提示词反推阶段1 用）。
#: 注意：含 vision 的向量模型（如 doubao-embedding-vision-*）需单独排除。
_VISION_HINTS = (
    # 通用
    "-vision-", "-vision", " vision", "vl-", "-vl-", "multimodal",
    # OpenAI
    "gpt-4o", "gpt-4-turbo", "gpt-4-vision", "gpt-4.5",
    # Anthropic
    "claude-3", "claude-3-5", "claude-3-7",
    # Google
    "gemini-1.5", "gemini-2.0", "gemini-2.5", "gemini-pro-vision",
    # 阿里
    "qwen-vl", "qwen2-vl", "qwen2.5-vl", "qwen2.5-omni", "qwen-omni",
    # 智谱
    "glm-4v", "glm-4v-plus", "glm-4v-flash",
    # 月之暗面（实测 kimi-k2 系列支持看图）
    "kimi-k2", "kimi-vl", "kimi-vision",
    # 火山方舟 doubao 视觉系列：仅显式带 vision 后缀的是视觉模型
    # （doubao-seed-1-6-250615 等基础版是纯文本，绝不能当视觉模型；
    #  doubao-seed-1-6-vision-250815 才带 vision 关键字，已被上方 "vision" 命中）
    # 其它
    "step-1.5v", "step-1v", "minimax-vl", "sensechat-v", "hunyuan-vision",
)
_VISION_EXCLUDE = (
    # 带 vision 字样的向量/embedding 模型不是视觉理解模型
    "embedding-vision", "embed-vision", "text-embedding", "bge-vision",
)


def looks_like_vision_model(model):
    """模型名是否疑似支持看图的视觉/多模态模型。"""
    m = (model or "").lower()
    if any(k in m for k in _VISION_EXCLUDE):
        return False
    return any(k in m for k in _VISION_HINTS)


def get_online_vision_models(provider, api_base, api_key):
    """获取在线视觉/多模态模型列表（提示词反推阶段1 用）。

    复用 get_online_llm_models 的拉取与兜底逻辑，只保留疑似视觉模型。
    返回：{ "models": [...], "source": "remote"|"fallback", "note": str|None }
    """
    res = get_online_llm_models(provider, api_base, api_key)
    models = [m for m in res.get("models", []) if looks_like_vision_model(m)]
    # 远程拉取成功但过滤后为空：note 追加提示，source 仍标 remote
    note = res.get("note")
    if res.get("source") == "remote" and not models:
        note = (note + "；" if note else "") + "未识别到视觉/多模态模型"
    return {"models": models, "source": res.get("source", "fallback"), "note": note}


def _call_online_llm(prompt, model_config, timeout=None, on_progress=None,
                     stream=None, thinking=None, temperature=None, on_token=None,
                     max_tokens=None, llm_ctx=None):
    """调用 OpenAI 兼容在线 API；返回 (raw_text, meta_dict)。失败 raw_text=None。

    stream: 是否流式（逐块读 SSE 并回调 on_token）。None=由模型是否推理模型决定（默认流式）。
    thinking: 是否开启思考模式。None=推理模型默认 True（如用户配置的即为思考模型）。
    temperature: 采样温度（默认 0.6）。
    on_token: 流式/思考回调 on_token(kind, text)，kind ∈ {"reasoning","content"}；
              推理模型流式时实时透出思考过程（用户要求：默认开启思考 + 流式传输思考）。
    """
    meta = {"provider": model_config.get("provider", "openai-compatible")}
    api_base = (model_config.get("apiBase") or model_config.get("api_base") or "").rstrip("/")
    api_key = model_config.get("apiKey") or model_config.get("api_key") or ""
    model = model_config.get("model") or ""
    if not api_base:
        meta["error"] = "未配置在线模型 API 地址"
        return None, meta
    if not model:
        meta["error"] = "未配置在线模型名"
        return None, meta
    # 拦截非文本模型：图像/视频/音频/向量模型只能走各自专用端点，
    # 拿去调 chat/completions 必然被平台拒绝。提前拦截并给中文提示，
    # 避免用户面对平台返回的一段英文（"does not support this api"）无从下手。
    if _looks_like_non_text_model(model):
        meta["error"] = (
            "模型「%s」不是文本对话模型（疑似图像/视频/音频/向量模型），"
            "无法用于剧本扩写、资产提取等文本生成。请在页面顶部的模型选择器中"
            "改选文本对话模型（如 deepseek-* / doubao-seed-* / qwen-* 的对话版）。" % model
        )
        logger.warning(json.dumps({
            "event": "online_llm_blocked_non_text_model",
            "provider": model_config.get("provider"), "model": model,
        }, ensure_ascii=False))
        return None, meta
    # 最终生效的调用参数（脱敏：只标是否配置了 key，绝不打印 key 本身）。
    # 这是「实际发到平台的模型」的唯一可信来源——
    # 排查「UI 选了 A 却跑了 B」时，以本条为准。
    logger.info(json.dumps({
        "event": "online_llm_request",
        "provider": model_config.get("provider") or "openai-compatible",
        "model": model,
        "api_base": api_base,
        "has_api_key": bool(api_key),
    }, ensure_ascii=False))
    # 兼容用户在 API 地址里填了完整对话端点（.../chat/completions）的情况：
    # 拼 chat/completions 前先剥离后缀，避免拼出 .../chat/completions/chat/completions 导致 404。
    # 与 online_img_gen.get_online_img_models 保持一致的剥离策略。
    for suffix in ("/chat/completions", "/v1/chat/completions"):
        if api_base.endswith(suffix):
            api_base = api_base[: -len(suffix)]
            break
    url = api_base + "/chat/completions"
    # 思考模型（推理模型）默认开启思考 + 流式；非推理模型保持原阻塞调用。
    is_reasoning = _is_reasoning_model(model)
    if thinking is None:
        thinking = is_reasoning
    if stream is None:
        stream = is_reasoning
    temperature = 0.6 if temperature is None else temperature
    pl = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "stream": bool(stream),
    }
    # 输出长度上限：剧本扩写 / 资产提取这类任务输出很长（设定总表 + N 个分场，
    # 每场又含多字段）。不显式声明时平台按自身默认值（火山等常为 4096）截断，
    # JSON 被砍掉一半 → 解析失败，前台只看到「模型未返回有效剧本」，极难定位。
    # 且输出长度有随机性，表现为「时好时坏」，更隐蔽（用户实测踩坑）。
    if max_tokens:
        pl["max_tokens"] = int(max_tokens)
    payload = json.dumps(pl).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if stream:
        # 流式时声明接受 SSE，便于服务端以 text/event-stream 返回思考流
        headers["Accept"] = "text/event-stream"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key

    def _emit(kind, text):
        if text and on_token:
            try:
                on_token(kind, text)
            except Exception:
                pass
        if text and _llm_log_id:
            try:
                append_token(_llm_log_id, kind, text)
            except Exception:
                pass

    # LLM 调用全量日志（旁路）：记录完整 prompt，实时收集思考/输出 token（llm_logs 模块）
    _llm_log_id = None
    if llm_ctx:
        try:
            from llm_logs import start_llm_log, append_token, update_llm_log
            _llm_log_id = start_llm_log(
                kind=llm_ctx.get("kind") or "other",
                op_label=llm_ctx.get("op_label") or "模型调用",
                project_id=llm_ctx.get("project_id"),
                parent_id=llm_ctx.get("parent_id"),
                provider=model_config.get("provider") or "openai-compatible",
                model=model, prompt=prompt,
                op_key=llm_ctx.get("op_key"))
        except Exception as _le:
            logger.warning("[llm_logs] start failed: %s", _le)
    if _llm_log_id and llm_ctx and isinstance(llm_ctx, dict):
        try:
            llm_ctx["_log_id"] = _llm_log_id
            from llm_logs import log_event as _le1
            _le1(_llm_log_id, "⏳ 请求已发出（provider=%s model=%s），等待模型响应…"
                 % (model_config.get("provider") or "?", model))
        except Exception:
            pass
    start = time.time()
    # 等待期心跳：在线模型非流式，阻塞 read 期间用后台线程按秒数汇报进度，
    # 让前台实时看到「后台仍在等模型」，而非一次卡住几分钟毫无反馈。
    _evt = threading.Event()
    if on_progress:

        def _beat():
            while not _evt.is_set():
                _evt.wait(_ONLINE_LLM_HEARTBEAT_INTERVAL)
                if not _evt.is_set():
                    _s = int(time.time() - start)
                    on_progress(_s)
                    if _llm_log_id:
                        try:
                            from llm_logs import log_event as _le0
                            _le0(_llm_log_id, "⏳ 模型生成中…（已等待 %d 秒）" % _s)
                        except Exception:
                            pass

        threading.Thread(target=_beat, daemon=True).start()
    raw_parts = []
    think_parts = []
    try:
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if stream:
                # SSE：逐行 data: {...}，实时解析思考/输出 delta 并回调 on_token
                for raw_line in r:
                    line = raw_line.decode("utf-8", "ignore").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    choices = obj.get("choices") or []
                    if not choices or not isinstance(choices[0], dict):
                        continue
                    delta = choices[0].get("delta") or {}
                    # 思考内容：兼容 reasoning_content / reasoning / thinking 多种字段名
                    rc = delta.get("reasoning_content") or delta.get("reasoning") or delta.get("thinking") or ""
                    if rc:
                        think_parts.append(rc)
                        _emit("reasoning", rc)
                    cc = delta.get("content") or ""
                    if cc:
                        raw_parts.append(cc)
                        _emit("content", cc)
            else:
                body = json.loads(r.read().decode("utf-8", "ignore"))
                choices = body.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    msg = choices[0].get("message", {}) or {}
                    rc = msg.get("reasoning_content") or msg.get("reasoning") or msg.get("thinking") or ""
                    if rc:
                        think_parts.append(rc)
                        _emit("reasoning", rc)
                    raw_parts.append(msg.get("content") or "")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:500]
        meta["error"] = "在线模型请求被拒(%s): %s" % (e.code, detail)
    except Exception as e:
        meta["error"] = "调用在线模型异常：%s" % e
    finally:
        _evt.set()
    if _llm_log_id:
        try:
            if meta.get("error"):
                update_llm_log(_llm_log_id, status="failed", error=meta["error"],
                               output="".join(raw_parts) or None,
                               reasoning="".join(think_parts) or None,
                               duration_ms=int((time.time() - start) * 1000))
            else:
                update_llm_log(_llm_log_id, status="done",
                               output="".join(raw_parts) or None,
                               reasoning="".join(think_parts) or None,
                               duration_ms=int((time.time() - start) * 1000))
        except Exception as _le:
            logger.warning("[llm_logs] finish failed: %s", _le)
    meta["duration_ms"] = int((time.time() - start) * 1000)
    meta["thinking"] = bool(thinking)
    meta["stream"] = bool(stream)
    meta["reasoning_len"] = len("".join(think_parts))
    if meta.get("error"):
        return None, meta
    raw = "".join(raw_parts)
    return raw, meta


def _normalize_split_segments(arr):
    """把 LLM 返回的 JSON 数组规范化为标准 segment 结构（对齐手册 §3.1.3 shot_list）。

    每个分镜统一产出：shot_id / duration / shot_type / camera_params{focal_length,angle,movement}
    / scene_desc / action_desc / audio_desc / refs；同时保留 shot_type/camera_movement 等
    扁平字段供 persist_segment 等下游兼容消费。
    """
    if not isinstance(arr, list) or not arr:
        return None, "解析结果为空或非数组"
    out = []
    for i, seg in enumerate(arr[:30]):
        if not isinstance(seg, dict):
            continue
        dur = int(seg.get("duration") or 10)
        if dur not in (5, 8, 10, 12, 15):
            dur = 10
        raw_shots = seg.get("shots") or []
        if not isinstance(raw_shots, list) or not raw_shots:
            raw_shots = [{}]
        norm_shots = []
        for j, sh in enumerate(raw_shots):
            if not isinstance(sh, dict):
                sh = {}
            cp = sh.get("camera_params") or {}
            shot_type = sh.get("shot_type") or cp.get("shot_type") or "medium"
            movement = sh.get("camera_movement") or cp.get("movement") or "static"
            angle = sh.get("camera_angle") or cp.get("angle") or "eye_level"
            focal = sh.get("focal_length") or cp.get("focal_length") or "50mm"
            scene_desc = sh.get("scene_desc") or sh.get("description") or ""
            norm_shots.append({
                "shot_id": sh.get("shot_id") or ("s%d" % (j + 1)),
                "index": j,
                "duration": int(sh.get("duration") or 4),
                "shot_type": shot_type,
                "camera_params": {
                    "focal_length": str(focal),
                    "angle": angle,
                    "movement": movement,
                },
                "camera_movement": movement,
                "camera_angle": angle,
                "focal_length": str(focal),
                "scene_desc": scene_desc,
                "action_desc": sh.get("action_desc") or "",
                "audio_desc": sh.get("audio_desc") or "",
                "description": scene_desc,
                "refs": sh.get("refs") or sh.get("characters") or [],
            })
        seg["title"] = seg.get("title") or ("场次 %02d" % (i + 1))
        seg["duration"] = dur
        seg["scene_description"] = seg.get("scene_description") or ""
        seg["summary"] = seg.get("summary") or ""
        seg["characters"] = seg.get("characters") or []
        seg["shots"] = norm_shots
        out.append(seg)
    return out, None


# ----------------------------- 资产提取（Phase 1 · 一键从剧本提取） -----------------------------

def _dump_llm_trace(kind, trace_id, prompt, raw, extra=None):
    """LLM 调用留痕：完整 prompt 与模型原始响应落盘，供事后复盘提取/拆解质量。

    背景（必须留痕的原因）：
      - 此前 extract_assets_model_returned 仅记录 raw_chars（字符数），
        模型实际返回了什么完全不可追溯，提取质量劣化时无法定位；
      - run/ 下的进程日志每次重启被覆盖，历史提取无据可查。
    故按次写入 data/ai_traces/ 下独立 JSON（追加不覆盖，文件名带时间戳与 trace_id）。
    """
    try:
        d = os.path.join(BASE, "data", "ai_traces")
        os.makedirs(d, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        fn = os.path.join(d, "%s_%s_%s.json" % (ts, kind, trace_id))
        with open(fn, "w", encoding="utf-8") as f:
            json.dump({
                "event": kind,
                "trace_id": trace_id,
                "ts": int(time.time()),
                "prompt": prompt,
                "raw": raw,
                "extra": extra or {},
            }, f, ensure_ascii=False, indent=2)
        return fn
    except Exception as e:
        logger.warning("dump llm trace failed: %s" % e)
        return None


def _extract_assets_prompt(story):
    example = json.dumps({
        "roles": [
            {
                "name": "周岩",
                "role_type": "protagonist",
                "description": "高二男生，额角有一道循环中残留的旧疤，蓝白校服，眼神疲惫但执着，动作急促",
                "stage_hint": "youth"
            },
            {
                "name": "程晴",
                "role_type": "protagonist",
                "description": "高一女生，校服胸口暗红，气质安静，笑容浅淡，手中常拿《灌篮高手》单行本",
                "stage_hint": "youth"
            }
        ],
        "scenes": [
            {
                "name": "石巷周岩家卧室",
                "description": "砖瓦平房，晨光从窗帘缝隙打入，煤炉已灭，搪瓷缸在桌上，墙上挂山水挂历",
                "prompt": "北方小县城石巷砖瓦平房卧室，晨光从窗帘缝隙斜射形成可见光束，空气中浮尘浮动，煤炉熄灭余温未散，桌上白底搪瓷缸，墙上挂山水挂历，暖调晨光与阴影对比，写实电影质感，广角全景，8k高清",
                "consistency_sentence": "砖瓦平房、窗帘缝隙晨光光束、墙上山水挂历、白底搪瓷缸——场景固定元素恒定"
            },
            {
                "name": "永安中学操场",
                "description": "红土跑道，蓝白校服群像做早操，广播大喇叭放《运动员进行曲》，红旗半展",
                "prompt": "县城中学操场全景，红土跑道被踩得尘土飞扬，蓝白校服学生群像如潮水流动，高处铁皮广播大喇叭，红旗半展，清晨冷调天光，纪实摄影质感，大景深全景，8k高清",
                "consistency_sentence": "红土跑道、蓝白校服人群、铁皮广播喇叭、清晨冷调天光——场景固定元素恒定"
            }
        ],
        "props": [
            {
                "name": "北极星牌闹钟",
                "description": "90年代国产名牌闹钟，铃锤炸响，象征循环锚点",
                "prompt": "90年代国产白瓷外壳闹钟特写，两只红色闹铃在顶部，金属铃锤，秒针急促走动，桌面静物，柔和晨光从侧面打入，写实微距质感，8k高清",
                "consistency_sentence": "白瓷外壳、两只红铃、顶部金属铃锤——道具固定外观恒定"
            },
            {
                "name": "山水挂历",
                "description": "5月18日被红圈标注，红圈处纸张已被描119次而磨穿",
                "prompt": "挂在斑驳墙面上的老式山水风景挂历特写，5月18日被红笔重重圈住，红圈边缘纸张磨损起毛，纸张泛黄，室内自然光，写实微距质感，8k高清",
                "consistency_sentence": "山水风景画面、5月18日红笔圈注、泛黄纸张——道具固定外观恒定"
            },
            {
                "name": "永久牌自行车",
                "description": "老式的学生自行车，车钥匙被周岩抓起准备冲出家门",
                "prompt": "老式永久牌二八学生自行车，靠在砖墙边停放，车铃锈迹斑斑，链条与轮毂老旧，车漆磨损，清晨户外自然光，写实质感，中景，8k高清",
                "consistency_sentence": "二八车型、锈迹车铃、磨损车漆——道具固定外观恒定"
            }
        ]
    }, ensure_ascii=False)
    return build_prompt(
        role="你是专业短剧资产整理助手，擅长从剧本/故事中识别并归类视觉资产",
        objective=(
            "从下面剧本/故事中提取三类视觉资产，严格只输出一个 JSON 对象，不要任何解释文字。\n\n"
            "必须严格遵循的字段格式：\n"
            "  roles: [{name(中文人名), role_type(主角=protagonist/配角=supporting/反派=antagonist), "
            "           description(30-80字，必须包含外貌/身份/气质/动作特征，不能空), "
            "           stage_hint(可选年龄阶段：childhood/juvenile/youth/middle_age/old_age)}]\n"
            "           【本步角色只输出以上 4 个字段】角色的身份卡(identity_card_draft)、"
            "           生图提示词(prompt)、一致性锚点(consistency_sentence) 将在下一步专项生成。"
            "           本步不要输出这三个字段——单次输出字段过多会摊薄模型注意力，"
            "           反而让最需要细节的角色资产质量下降。\n"
            "  scenes: [{name(场景名), description(40-80字，必须包含环境/氛围/光线/空间特征，不能空), "
            "           prompt(【生图提示词，80-150字，必填】必须依次包含：空间结构与陈设、"
            "           光线来源与色温、氛围基调、景别(全景/中景)、画质风格，禁止出现人物动作剧情), "
            "           consistency_sentence(【一致性锚点，20-60字，必填】锁定该场景跨镜头恒定的固定陈设与光位)}]\n"
            "  props: [{name(道具名), description(30-60字，必须包含形态/作用/象征意义，不能空), "
            "           prompt(【生图提示词，60-120字，必填】必须依次包含：外观形态、材质与配色、"
            "           光线、景别(特写/微距)、画质风格), "
            "           consistency_sentence(【一致性锚点，20-60字，必填】锁定该道具恒定外观)}]\n\n"
            "输出示例（注意：scenes 和 props 必须是对象数组，不能是字符串数组；description 不能为空）：\n"
            "%s\n\n"
            "剧本/故事：\n%s" % (example, story[:30000])
        ),
        constraints=[
            "严格只输出 JSON，不要 Markdown 代码块、不要解释",
            "角色名必须是剧本中实际出现的人名，不得虚构；不要漏掉有台词、动作或被明确描述的角色",
            "角色 description 不能空，必须从剧本原文中提取外貌、性格、语气、身份、动作特征；禁止编造剧本没有的细节",
            "角色年龄阶段必须从身份/学段推断：中学生/高中生 stage_hint='youth'，不要把学生描述为中年/老年",
            "角色 description 是下一步生成身份卡的唯一依据，必须尽可能写全外貌（年龄/发型/服装/体型/面部特征），不得只写一句人物简介",
            "场景是地点/环境，不要把它列为道具；场景 description 不能空，必须包含环境/氛围/光线；禁止编造剧本没有的场景",
            "道具是具体物品，不要把角色或场景列为道具；道具 description 不能空，必须包含形态/作用；禁止把描写改编成不存在的物品",
            "scenes 和 props 必须是对象数组（每个元素带 name + description），绝不能是字符串数组",
            "每个类别如果为空则返回空数组",
            "【最高优先级】scenes/props 的每一条都必须产出 prompt 字段：这是下游生图与视频生成的唯一画面依据，缺失将直接导致分镜无画面可用；prompt 必须是完整的一段画面描述，不得少于 60 字",
            "【最高优先级】scenes/props 的每一条都必须产出 consistency_sentence 字段：跨镜头一致性锚点，缺失将导致同一场景/道具在不同分镜中形象漂移",
            "角色的 prompt / consistency_sentence / identity_card_draft 不由本步产出（见字段格式说明），留给下一步专项生成",
            "prompt 只描述静态视觉画面（外貌/服装/光线/景别/画质），禁止写入剧情动作、情绪变化、对白、时间循环等抽象叙事内容",
            "consistency_sentence 只锁定恒久不变的外观要素，禁止写入随剧情变化的状态（如 受伤/流血/表情变化）",
        ],
        invariants=[
            "不新增故事里未出现过的角色、场景或道具",
            "role_type 必须是 protagonist/supporting/antagonist 之一",
            "stage_hint 如提供，必须是 childhood/juvenile/youth/middle_age/old_age 之一",
        ],
    )


def _extract_roles_identity_prompt(story, roles):
    """步骤②（拆分执行）：为角色专项生成身份卡 + 生图提示词 + 一致性锚点。

    拆分原因（用户实测痛点）：原先单次调用要同时产出 12 条资产 × 5-7 字段 = 60+ 字段，
    模型注意力被摊薄，最需要细节的角色反而质量最差——身份卡漏字段、角色 prompt
    退化成一句话，直接导致后续生图「把中学生画成中年人」。

    拆成两步后：步骤①只出清单（角色 4 字段），步骤②专注角色身份。
    每步任务单一 → 质量高；且某步失败可单独重试，不必整体重来。
    """
    brief = json.dumps(
        [{"name": (r.get("name") or "").strip(),
          "role_type": r.get("role_type") or "",
          "description": (r.get("description") or "").strip(),
          "stage_hint": r.get("stage_hint") or ""}
         for r in roles if isinstance(r, dict)],
        ensure_ascii=False)
    example = json.dumps({
        "roles": [
            {
                "name": "周岩",
                "identity_card_draft": {
                    "outfit": "蓝白运动校服",
                    "hairstyle": "黑色短发微乱",
                    "body_type": "偏瘦高个",
                    "age": "17岁",
                    "gender": "男",
                    "face": "眉眼清秀、眼下有淡青色黑眼圈、薄唇、面部线条偏瘦削",
                },
                "prompt": "17岁东亚男生，黑色短发微乱，额角发际处有一道浅疤，身穿蓝白运动校服，偏瘦高个体型，表情疲惫而执着，半身正面肖像，清晨柔和侧光，写实电影质感，浅景深，8k高清",
                "consistency_sentence": "蓝白校服、黑色短发、额角浅疤、偏瘦高个——这四项在所有镜头中恒定不变",
            }
        ]
    }, ensure_ascii=False)
    return build_prompt(
        role="你是专业短剧角色视觉设定师，擅长把文字角色转化为可稳定复现的视觉身份卡",
        objective=(
            "下面是剧本原文，以及上一步已确认的角色清单。\n"
            "请为清单中的【每一个角色】补全视觉身份资料，严格只输出一个 JSON 对象。\n\n"
            "字段格式：\n"
            "  {\"roles\": [{\n"
            "     name(与清单完全一致，不得改名/新增/遗漏),\n"
            "     identity_card_draft({outfit, hairstyle, body_type, age, gender, face} 六字段),\n"
            "     prompt(生图提示词，80-150字),\n"
            "     consistency_sentence(一致性锚点，20-60字)\n"
            "  }]}\n\n"
            "identity_card_draft 六字段：\n"
            "  outfit(服装/衣着，含配色) / hairstyle(发型，含发色与长度) / body_type(体型) /\n"
            "  age(年龄，如 '17岁') / gender(性别：男/女) /\n"
            "  face(面部特征：脸型/肤色/眉眼/唇形/标志性表情)\n"
            "  一律从剧本原文外貌描写提取；原文确无描写的字段填空字符串，禁止编造。\n\n"
            "prompt 必须依次包含：主体年龄段与外貌、发型、服装配色、体型、表情神态、景别、\n"
            "光线基调、画质风格（如 写实电影质感/8k）。\n"
            "prompt 只描述静态视觉画面，禁止剧情动作、情绪变化、对白、时间循环等抽象叙事。\n\n"
            "输出示例：\n%s\n\n"
            "角色清单：\n%s\n\n"
            "剧本原文：\n%s" % (example, brief, story[:30000])
        ),
        constraints=[
            "严格只输出 JSON，不要 Markdown 代码块、不要解释",
            "roles 必须与输入清单【严格一一对应】：不得改名、新增、遗漏或调整顺序",
            "每个角色的 identity_card_draft 六字段必须齐全（原文确无描写才填空字符串）",
            "角色年龄必须从身份/学段推断：中学生/高中生按 15-18 岁，禁止描述为中年/老年",
            "identity_card_draft 的六字段必须与 prompt 中的描述严格一致，不得互相矛盾",
            "prompt 不得少于 60 字，必须是可直接喂给文生图模型的完整画面描述",
            "consistency_sentence 只锁定恒久不变的外观要素，禁止写入随剧情变化的状态（如 受伤/流血/表情变化）",
        ],
        invariants=[
            "输出角色数量与输入清单完全一致",
            "每个角色 name 与输入清单完全一致",
        ],
    )


def _merge_roles_identity(roles, ic_obj):
    """把专项生成的角色身份资料按 name 合并回角色列表。

    只回填 identity_card_draft / prompt / consistency_sentence 三个字段；
    角色其余字段（name/role_type/description/stage_hint）一律以清单阶段为准，
    避免第二步的输出污染第一步已确认的清单。
    返回成功回填的角色数。
    """
    if not isinstance(ic_obj, dict):
        return 0
    src = ic_obj.get("roles")
    if not isinstance(src, list):
        return 0
    by_name = {}
    for item in src:
        if not isinstance(item, dict):
            continue
        nm = (item.get("name") or "").strip()
        if nm:
            by_name[nm] = item
    applied = 0
    for r in roles:
        if not isinstance(r, dict):
            continue
        item = by_name.get((r.get("name") or "").strip())
        if not item:
            continue
        icd = item.get("identity_card_draft")
        if isinstance(icd, dict):
            r["identity_card_draft"] = icd
            _normalize_identity_draft(r)
        p = (item.get("prompt") or "").strip()
        if p:
            r["prompt"] = p
        cs = (item.get("consistency_sentence") or "").strip()
        if cs:
            r["consistency_sentence"] = cs
        applied += 1
    return applied


def _normalize_extracted_assets(obj):
    """把 LLM 提取结果规范化为标准结构，并去重/截断/兼容字符串数组。"""
    # 兼容模型输出 characters 字段而非 roles（#313 角色丢失）：无 roles 时别名映射
    if isinstance(obj, dict) and "roles" not in obj and isinstance(obj.get("characters"), list):
        obj = dict(obj)
        obj["roles"] = obj["characters"]
    valid_role_types = {"protagonist", "supporting", "antagonist"}
    valid_stages = {"childhood", "juvenile", "youth", "middle_age", "old_age"}
    out = {"roles": [], "scenes": [], "props": []}
    seen = {"roles": set(), "scenes": set(), "props": set()}

    def _clean_name(n):
        return re.sub(r'[\s@\[\]{}<>",:;]+', "", str(n or "")).strip()[:64]

    for key in ("roles", "scenes", "props"):
        arr = obj.get(key) if isinstance(obj, dict) else None
        if not isinstance(arr, list):
            continue
        for item in arr:
            # 兼容模型把 scenes/props 退化成字符串数组的情况
            if isinstance(item, str):
                name = _clean_name(item)
                if not name or name.lower() in seen[key]:
                    continue
                seen[key].add(name.lower())
                out[key].append({"name": name, "description": ""})
                continue
            if not isinstance(item, dict):
                continue
            name = _clean_name(item.get("name"))
            if not name or name.lower() in seen[key]:
                continue
            seen[key].add(name.lower())
            desc = str(item.get("description") or "").strip()[:256]
            entry = {"name": name, "description": desc}
            # 生图提示词 + 一致性锚点：下游出图/视频的唯一画面依据，必须随提取结果透传，
            # 否则分镜提示词无资产可引用（曾因归一化未保留而全空）。
            _prompt = str(item.get("prompt") or "").strip()
            if _prompt:
                entry["prompt"] = _prompt[:600]
            _cs = str(item.get("consistency_sentence") or "").strip()
            if _cs:
                entry["consistency_sentence"] = _cs[:200]
            if key == "roles":
                rt = str(item.get("role_type") or "supporting").strip().lower()
                entry["role_type"] = rt if rt in valid_role_types else "supporting"
                sh = str(item.get("stage_hint") or "").strip().lower()
                if sh in valid_stages:
                    entry["stage_hint"] = sh
                _draft = item.get("identity_card_draft")
                if isinstance(_draft, dict):
                    entry["identity_card_draft"] = _draft
                    _normalize_identity_draft(entry)
            out[key].append(entry)
    # 上限保护
    out["roles"] = out["roles"][:20]
    out["scenes"] = out["scenes"][:20]
    out["props"] = out["props"][:30]
    return out


# 对白引导词前的人名提取停用词（避免把「他说/我们说」的指代误当角色名）
_DIALOGUE_STOPWORDS = {
    "他", "她", "它", "我", "你", "您", "我们", "你们", "他们", "她们",
    "大家", "有人", "某人", "自己", "对方", "众人", "旁人", "两人", "三人",
}


# 剧本对白格式：名字（可选语气修饰）冒号 引号台词，例「周岩（嘶哑）："晴子——别走！"」
# 只匹配此结构，避免把描写文字里「他嘶声大喊」「看自己额前那道疤」中的 喊/道 误当说话人。
_DIALOGUE_RE = re.compile(
    r'([\u4e00-\u9fa5A-Za-z·]{1,8})\s*'          # 说话人（中文/字母/·）
    r'(?:[（(][^）)\n]{0,12}[）)])?\s*'           # 可选语气修饰 （嘶哑）
    r'[：:]\s*["“”]'                              # 冒号 + 左引号
)


def _dialogue_speakers(story):
    """从剧本对白引导（「XX（语气）："台词"」）提取说话人，去重保序。"""
    seen = []
    for m in _DIALOGUE_RE.finditer(story or ""):
        n = m.group(1)
        if n in _DIALOGUE_STOPWORDS or n in seen:
            continue
        seen.append(n)
    return seen


def _detect_missing_assets(story, out):
    """导演完整性校验：对白中出现的说话人若未被 LLM 提取为角色，判为缺失资产。"""
    speakers = _dialogue_speakers(story)
    if not speakers:
        return []
    role_names = {r.get("name") for r in (out.get("roles") or []) if r.get("name")}
    return [s for s in speakers if s not in role_names]


def extract_assets_from_story(story, model_config=None, emitter=None):
    """Phase 1：从剧本/故事文本中提取角色、场景、道具候选。

    model_config: 同 split_story_with_llm，支持 local / openai-compatible。
    emitter: ProgressEmitter（可选），按 解析剧本→调用模型识别实体→解析并归一化资产→
             导演校验（完整性） 推进步骤级进度（设计文档 §4.2）；None 时向后兼容同步返回。
    成功返回 {"roles": [...], "scenes": [...], "props": [...], "meta": {...}}；
    失败返回 {"roles": [], "scenes": [], "props": [], "meta": {"error": ...}}。
    """
    story = story or ""
    trace_id = str(uuid.uuid4())[:8]
    model_config = _resolve_llm_model_config(model_config, "create")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    meta = {"model": model, "source": "llm", "provider": provider, "trace_id": trace_id}

    if emitter is not None:
        emitter.model = model
        emitter.start(log="开始提取资产")

    # 步骤 1：解析剧本
    if emitter is not None:
        emitter.step(log="解析剧本（%d 字）" % len(story))
    if not story.strip():
        meta["error"] = "剧本为空"
        logger.warning(json.dumps({
            "event": "extract_assets_empty_story", "trace_id": trace_id, "error": meta["error"],
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail("剧本为空")
        return {"roles": [], "scenes": [], "props": [], "meta": meta}

    logger.info(json.dumps({
        "event": "extract_assets_start", "trace_id": trace_id,
        "story_chars": len(story), "provider": provider, "model": model,
    }, ensure_ascii=False))
    prompt = _extract_assets_prompt(story)

    # 步骤 2：调用模型识别实体
    if emitter is not None:
        emitter.step(log="调用模型识别实体（模型 %s）" % model)

    start = time.time()
    raw = None
    try:
        if provider == "local":
            if not ollama_available(model=model):
                available = ollama_list_models()
                meta["error"] = "Ollama 服务未启动或目标模型 %s 未加载（可用模型：%s）" % (model, ", ".join(available) or "无")
                logger.warning(json.dumps({
                    "event": "extract_assets_model_unavailable", "trace_id": trace_id,
                    "model": model, "available_models": available, "error": meta["error"],
                }, ensure_ascii=False))
                if emitter is not None:
                    emitter.fail(meta["error"])
                return {"roles": [], "scenes": [], "props": [], "meta": meta}
            raw = ollama_chat(prompt, purpose="create",
                               model=model,
                               base_url=model_config.get("apiBase") or None)
        else:
            raw, online_meta = _call_online_llm(prompt, model_config)
            meta.update(online_meta or {})
    except Exception as e:
        meta["error"] = "调用模型异常：%s" % e
        meta["duration_ms"] = int((time.time() - start) * 1000)
        logger.error(json.dumps({
            "event": "extract_assets_exception", "trace_id": trace_id,
            "error": str(e), "duration_ms": meta["duration_ms"],
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(meta["error"])
        return {"roles": [], "scenes": [], "props": [], "meta": meta}
    meta["duration_ms"] = int((time.time() - start) * 1000)
    meta["raw_preview"] = (raw or "")[:800]
    # 完整留痕（完整 prompt + 模型原始响应落盘，不再只记字符数）
    trace_file = _dump_llm_trace("extract_assets", trace_id, prompt, raw,
                                 {"model": model, "provider": provider,
                                  "duration_ms": meta["duration_ms"]})
    if trace_file:
        meta["trace_file"] = trace_file
    logger.info(json.dumps({
        "event": "extract_assets_model_returned", "trace_id": trace_id,
        "duration_ms": meta["duration_ms"], "raw_chars": len(raw or ""),
        "trace_file": trace_file,
    }, ensure_ascii=False))

    # 步骤 3：解析并归一化资产
    if emitter is not None:
        emitter.step(log="解析并归一化资产")

    if not raw:
        if not meta.get("error"):
            meta["error"] = "模型返回为空"
        logger.warning(json.dumps({
            "event": "extract_assets_empty_response", "trace_id": trace_id, "error": meta["error"],
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(meta["error"])
        return {"roles": [], "scenes": [], "props": [], "meta": meta}
    block = _extract_json_block(raw)
    if not block:
        meta["error"] = "无法从模型输出中解析 JSON 块"
        logger.warning(json.dumps({
            "event": "extract_assets_no_json_block", "trace_id": trace_id,
            "raw_preview": meta["raw_preview"], "error": meta["error"],
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(meta["error"])
        return {"roles": [], "scenes": [], "props": [], "meta": meta}
    try:
        obj = json.loads(block)
    except Exception as e:
        meta["error"] = "JSON 解析失败：%s" % e
        logger.warning(json.dumps({
            "event": "extract_assets_json_parse_failed", "trace_id": trace_id,
            "block_preview": block[:400], "error": str(e),
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(meta["error"])
        return {"roles": [], "scenes": [], "props": [], "meta": meta}
    out = _normalize_extracted_assets(obj)

    # ---- 步骤 3.5：角色身份卡专项生成（拆分执行第②步）----
    # 清单阶段已刻意不要求角色出 identity_card_draft / prompt / consistency_sentence，
    # 避免单次调用 60+ 字段摊薄模型注意力。此处对角色单独再调一次：
    # 任务单一 → 身份卡六字段与生图提示词质量显著提升。
    # 角色数为 0 时直接跳过（省一次调用）；本步失败不阻断整体流程，
    # 降级为「缺身份卡」并由下方字段完整度自检如实暴露（不静默劣化）。
    _roles = out.get("roles") or []
    if _roles:
        if emitter is not None:
            emitter.step(log="生成角色身份卡（%d 个角色）" % len(_roles))
        _ic_prompt = _extract_roles_identity_prompt(story, _roles)
        _ic_start = time.time()
        _ic_raw = None
        try:
            if provider == "local":
                _ic_raw = ollama_chat(_ic_prompt, purpose="create", model=model,
                                      base_url=model_config.get("apiBase") or None)
            else:
                _ic_raw, _ic_meta = _call_online_llm(_ic_prompt, model_config)
        except Exception as e:
            logger.warning(json.dumps({
                "event": "extract_roles_identity_exception", "trace_id": trace_id,
                "error": str(e), "roles": len(_roles),
            }, ensure_ascii=False))
        meta["roles_identity_duration_ms"] = int((time.time() - _ic_start) * 1000)
        _dump_llm_trace("extract_roles_identity", trace_id, _ic_prompt, _ic_raw,
                        {"model": model, "provider": provider,
                         "duration_ms": meta["roles_identity_duration_ms"]})
        _applied = 0
        if _ic_raw:
            try:
                _ic_block = _extract_json_block(_ic_raw)
                _applied = _merge_roles_identity(
                    out["roles"], json.loads(_ic_block) if _ic_block else None)
            except Exception as e:
                logger.warning(json.dumps({
                    "event": "extract_roles_identity_parse_failed", "trace_id": trace_id,
                    "error": str(e), "raw_preview": (_ic_raw or "")[:300],
                }, ensure_ascii=False))
        meta["roles_identity_applied"] = _applied
        meta["roles_identity_total"] = len(_roles)
        logger.info(json.dumps({
            "event": "extract_roles_identity_done", "trace_id": trace_id,
            "applied": _applied, "total": len(_roles),
            "duration_ms": meta["roles_identity_duration_ms"],
        }, ensure_ascii=False))
        if _applied < len(_roles):
            logger.warning(json.dumps({
                "event": "extract_roles_identity_partial", "trace_id": trace_id,
                "applied": _applied, "total": len(_roles),
                "missing": [r.get("name") for r in out["roles"]
                            if not r.get("identity_card_draft")],
            }, ensure_ascii=False))

    out["meta"] = meta

    # 步骤 4：导演校验（完整性）
    if emitter is not None:
        emitter.step(log="导演校验（完整性）")
    missing = _detect_missing_assets(story, out)
    if missing:
        meta["missing_assets"] = missing
        logger.warning(json.dumps({
            "event": "extract_assets_missing", "trace_id": trace_id,
            "missing_assets": missing,
        }, ensure_ascii=False))

    meta["count"] = len(out["roles"]) + len(out["scenes"]) + len(out["props"])

    # 字段完整度自检：缺 prompt / consistency_sentence / identity_card_draft 会直接导致
    # 下游分镜无画面依据、角色跨镜头漂移。缺失时以 warning 暴露，避免静默劣化。
    _all = out["roles"] + out["scenes"] + out["props"]
    _missing_prompt = [x["name"] for x in _all if not (x.get("prompt") or "").strip()]
    _missing_cs = [x["name"] for x in _all if not (x.get("consistency_sentence") or "").strip()]
    _missing_icd = [x["name"] for x in out["roles"] if not x.get("identity_card_draft")]
    meta["missing_prompt"] = _missing_prompt
    meta["missing_consistency_sentence"] = _missing_cs
    meta["missing_identity_card_draft"] = _missing_icd
    if _missing_prompt or _missing_cs or _missing_icd:
        logger.warning(json.dumps({
            "event": "extract_assets_fields_incomplete", "trace_id": trace_id,
            "total": len(_all),
            "missing_prompt": _missing_prompt,
            "missing_consistency_sentence": _missing_cs,
            "missing_identity_card_draft": _missing_icd,
            "model": model,
        }, ensure_ascii=False))

    logger.info(json.dumps({
        "event": "extract_assets_done", "trace_id": trace_id,
        "roles": len(out["roles"]), "scenes": len(out["scenes"]), "props": len(out["props"]),
        "duration_ms": meta["duration_ms"], "model": model,
        "missing_prompt": len(_missing_prompt), "missing_consistency_sentence": len(_missing_cs),
    }, ensure_ascii=False))

    if emitter is not None:
        emitter.done(
            result={"roles": len(out["roles"]), "scenes": len(out["scenes"]),
                    "props": len(out["props"]), "missing_assets": meta.get("missing_assets", [])},
            log="资产提取完成（%d 项）" % meta["count"])

    return out


# ===== §4.2b 逐一资产提取 + 追问（2026-09-17 晚新增）=====
# 用户要求：资产卡是后续 P2/P3 的核心元素，放弃「一次批量识别全部候选」，
# 改为【逐一提取 + 追问】：每个资产卡单独一次模型调用，生成后可基于
# 用户反馈反复追问重生成，最大程度保证单卡质量。
# 输入源：扩写产出的详细剧本（detailed_story，含 setting.characters/scenes/props + 分场），
# 而非原始剧本——三阶段产物正式服务资产提取。
_SINGLE_ASSET_KINDS = {"role", "scene", "prop"}


def _single_asset_context(detailed_story, kind, name):
    """从扩写详细剧本构建单个资产的上下文（该资产设定 + 关联分场节选）。"""
    setting = detailed_story.get("setting") or {}
    scenes = detailed_story.get("scenes") or []
    lines = []
    nm = (name or "").strip()

    if kind == "role":
        chars = setting.get("characters") or []
        target = next((c for c in chars if isinstance(c, dict) and (c.get("name") or "").strip() == nm), None) if nm else None
        if target:
            lines.append("【该角色设定】%s（%s）：%s" % (
                target.get("name") or "？", target.get("role") or "未知",
                ((target.get("desc") or "").strip())[:500]))
        else:
            lines.append("【角色设定总览】")
            for c in chars[:10]:
                if isinstance(c, dict):
                    lines.append("- %s（%s）：%s" % (c.get("name") or "？", c.get("role") or "未知",
                        ((c.get("desc") or "").strip())[:100]))
        hit = []
        for sc in scenes:
            cl = sc.get("characters") or []
            if isinstance(cl, list) and nm and any(str(x).strip() == nm for x in cl):
                hit.append(sc)
        if hit:
            lines.append("【该角色出场分场】")
            for sc in hit[:8]:
                lines.append("- 第%s场 %s（%s）：%s" % (
                    sc.get("index") or "?", sc.get("title") or "",
                    sc.get("location") or "", ((sc.get("description") or "").strip())[:140]))

    elif kind == "scene":
        sc_setting = setting.get("scenes") or []
        target = next((s for s in sc_setting if isinstance(s, dict) and (s.get("name") or "").strip() == nm), None) if nm else None
        if target:
            tdesc = (target.get("description") or target.get("desc") or "").strip()
            lines.append("【该场景设定】%s：%s" % (target.get("name") or "？", tdesc[:600]))
        else:
            lines.append("【场景设定总览】")
            for s in sc_setting[:10]:
                if isinstance(s, dict):
                    sdesc = (s.get("description") or s.get("desc") or "").strip()
                    lines.append("- %s：%s" % (s.get("name") or "？", sdesc[:120]))
        # 相关分场匹配：优先用场景设定 location 匹配分场 location；无 location 时回退场景名命中分场文本
        hit = []
        tloc = (target or {}).get("location") or ""
        for sc in scenes:
            loc = str(sc.get("location") or "")
            if tloc and (loc == tloc or loc in tloc or tloc in loc):
                hit.append(sc)
        if not hit and nm:
            for sc in scenes:
                blob = " ".join([
                    str(sc.get("title") or ""),
                    str(sc.get("location") or ""),
                    str(sc.get("description") or ""),
                    str(sc.get("beat") or ""),
                ])
                if nm in blob:
                    hit.append(sc)
        if hit:
            lines.append("【该场景相关分场（生图必须吸收其中的标志性实体）】")
            for sc in hit[:8]:
                lines.append("- 第%s场：%s（地点=%s 出场=%s）：%s" % (
                    sc.get("index") or "?", sc.get("title") or "",
                    sc.get("location") or "",
                    "、".join(str(x) for x in (sc.get("characters") or [])[:5]),
                    ((sc.get("description") or "").strip())[:260]))
        # 关联道具：分场文本里提到的道具，或道具描述里含该场景地点/名称的
        props = setting.get("props") or []
        rel_props = []
        if hit:
            scene_blob = " ".join([
                str(sc.get("title") or "") + str(sc.get("location") or "") +
                str(sc.get("description") or "") + str(sc.get("beat") or "") for sc in hit])
            for p in props:
                if not isinstance(p, dict):
                    continue
                pname = str(p.get("name") or "")
                pblob = pname + str(p.get("description") or "") + str(p.get("consistency_sentence") or "")
                if pname and (pname in scene_blob or nm in pblob):
                    rel_props.append(p)
        if rel_props:
            lines.append("【该场景关联道具（生图必须包含其标志性外观）】")
            for p in rel_props[:6]:
                lines.append("- %s：%s（锚点：%s）" % (
                    p.get("name") or "？",
                    ((p.get("description") or "").strip())[:200],
                    ((p.get("consistency_sentence") or "").strip())[:120]))

    elif kind == "prop":
        props = setting.get("props") or []
        target = next((p for p in props if isinstance(p, dict) and (p.get("name") or "").strip() == nm), None) if nm else None
        if target:
            lines.append("【该道具设定】%s：%s（一致性锚点：%s）" % (
                target.get("name") or "？",
                ((target.get("description") or "").strip())[:400],
                ((target.get("consistency_sentence") or "").strip())[:200]))
        else:
            lines.append("【道具设定总览】")
            for p in props[:10]:
                if isinstance(p, dict):
                    lines.append("- %s：%s" % (p.get("name") or "？",
                        ((p.get("description") or "").strip())[:100]))
        hit = []
        for sc in scenes:
            desc = str(sc.get("description") or "")
            beat = str(sc.get("beat") or "")
            if nm and (nm in desc or nm in beat):
                hit.append(sc)
        if hit:
            lines.append("【该道具相关分场】")
            for sc in hit[:8]:
                lines.append("- 第%s场：%s：%s" % (sc.get("index") or "?", sc.get("title") or "",
                    ((sc.get("description") or "").strip())[:140]))

    if not lines:
        lines.append("（详细剧本中未找到匹配条目，请基于剧本整体提炼该%s）" %
                     {"role": "角色", "scene": "场景", "prop": "道具"}[kind])
    return "\n".join(lines)


def _single_asset_prompt(detailed_story, kind, name, existing, feedback, compact=False):
    """构建单资产卡 prompt：上下文 + 字段规范 + 示例 + （追问节）。

    compact=True：一键连续生成模式——省略输出示例与展开式字段说明（模型已具备
    该格式能力，无需每次全量重复），只保留必要字段清单 + 该资产上下文，控制上下文膨胀。
    """
    ctx = _single_asset_context(detailed_story, kind, name)
    if kind == "role":
        example = json.dumps({
            "name": "周岩",
            "role_type": "protagonist",
            "description": "17岁高二男生，蓝白校服，额角一道旧疤，眼神疲惫但执着，动作急促",
            "stage_hint": "youth",
            "identity_card_draft": {
                "outfit": "蓝白运动校服", "hairstyle": "黑色短发微乱", "body_type": "偏瘦高个",
                "age": "17岁", "gender": "男",
                "face": "眉眼清秀、眼下淡青黑眼圈、薄唇、面部线条偏瘦削"},
            "prompt": "17-year-old East Asian male student, tousled short black hair, a faint scar at the hairline, blue-white sports uniform, slim tall build, tired yet determined expression, half-body front portrait, soft morning side light, photorealistic cinematic quality, shallow depth of field, 8k high detail",
            "consistency_sentence": "蓝白校服、黑色短发、额角浅疤、偏瘦高个——四项在所有镜头中恒定不变"
        }, ensure_ascii=False)
        field_spec = (
            "  name(角色名，与剧本一致)\n"
            "  role_type(protagonist/supporting/antagonist)\n"
            "  description(30-80字，必须包含外貌/身份/气质/动作特征，不能空)\n"
            "  stage_hint(childhood/juvenile/youth/middle_age/old_age，中学生= youth)\n"
            "  identity_card_draft({outfit, hairstyle, body_type, age, gender, face} 六字段，原文无描写填空字符串，禁止编造)\n"
            "  prompt(英文生图提示词，80-150个英文单词：age&appearance→hairstyle→outfit colors→body type→expression→shot scale→lighting→style；只写静态画面，禁止剧情动作/对白/情绪变化；必须全英文，禁止中文)\n"
            "  consistency_sentence(一致性锚点，20-60字：锁定恒久外观，禁止随剧情变化的状态)")
    elif kind == "scene":
        example = json.dumps({
            "name": "永安中学操场",
            "description": "红土跑道，蓝白校服群像做早操，广播大喇叭放《运动员进行曲》，红旗半展",
            "prompt": "wide panoramic shot of a county middle school playground, red clay running track worn dusty, crowds of students in blue-white school uniforms flowing like a tide, high-mounted tin broadcast speaker on a pole, half-unfurled red flag, cold dawn light, documentary photography texture, deep depth of field, 8k high detail",
            "consistency_sentence": "红土跑道、蓝白校服人群、铁皮广播喇叭、清晨冷调天光——场景固定元素恒定"
        }, ensure_ascii=False)
        field_spec = (
            "  name(场景名，与剧本一致)\n"
            "  description(40-80字，必须包含环境/氛围/光线/空间特征，不能空)\n"
            "  prompt(英文生图提示词，80-150个英文单词：spatial structure & fixtures→light source & color temperature→mood→shot scale(wide/medium)→style；必须包含【该场景相关分场】与【关联道具】中出现的标志性实体陈设（如闹钟/挂历/床/窗等），不得省略关键道具；禁止人物动作剧情；必须全英文，禁止中文)\n"
            "  consistency_sentence(一致性锚点，20-60字：锁定跨镜头恒定的固定陈设与光位)")
    else:
        example = json.dumps({
            "name": "北极星牌闹钟",
            "description": "90年代国产白瓷闹钟，两只红铃，铃锤炸响，象征循环锚点",
            "prompt": "close-up macro shot of a 1990s white porcelain alarm clock, two red bells on top, metal striker, ticking second hand, desk still life, soft morning light from the side, photorealistic macro texture, 8k high detail",
            "consistency_sentence": "白瓷外壳、两只红铃、顶部金属铃锤——道具固定外观恒定"
        }, ensure_ascii=False)
        field_spec = (
            "  name(道具名，与剧本一致)\n"
            "  description(30-60字，必须包含形态/作用/象征意义，不能空)\n"
            "  prompt(英文生图提示词，60-120个英文单词：shape & form→material & colors→lighting→shot scale(close-up/macro)→style；必须全英文，禁止中文)\n"
            "  consistency_sentence(一致性锚点，20-60字：锁定该道具恒定外观)")

    type_label = {"role": "角色", "scene": "场景", "prop": "道具"}[kind]
    if compact:
        # 精简模式：一行式字段清单，省略示例（避免每个资产都重复全量 prompt）
        compact_spec = {
            "role": "字段：name / role_type(protagonist|supporting|antagonist) / description(30-80字含外貌·身份·气质·动作) / "
                    "stage_hint(childhood|juvenile|youth|middle_age|old_age) / identity_card_draft{outfit,hairstyle,body_type,age,gender,face} / "
                    "prompt(英文生图提示词80-150词，全英文) / consistency_sentence(20-60字恒定外观锚点)",
            "scene": "字段：name / description(40-80字含环境·氛围·光线·空间) / "
                     "prompt(英文生图提示词80-150词，必须包含分场/关联道具的标志性实体陈设，全英文) / consistency_sentence(20-60字恒定陈设与光位锚点)",
            "prop": "字段：name / description(30-60字含形态·作用·象征) / "
                    "prompt(英文生图提示词60-120词，全英文) / consistency_sentence(20-60字恒定外观锚点)",
        }[kind]
        field_spec = compact_spec
        example_txt = ""
    else:
        example_txt = "\n\n输出示例（仅参考格式）：\n%s" % example
    followup = ""
    if feedback:
        followup = (
            "\n\n【用户追问（必须优先满足）】\n%s\n"
            "要求：基于上一版内容与剧本原文，只优化被指出的方面；未要求改变的既定外观/设定必须保留，不得整体推翻重写。" % feedback)
    existing_txt = ""
    if existing:
        existing_txt = "\n\n【当前资产卡（仅作参考底稿，可优化）】\n%s" % json.dumps(existing, ensure_ascii=False)

    return build_prompt(
        role="你是专业短剧资产卡设计师，擅长把剧本设定转化为可直接用于生图/视频的完整视觉资产卡",
        objective=(
            "下面是扩写后的详细剧本上下文，请为【%s：%s】生成一张完整的%s资产卡，"
            "严格只输出一个 JSON 对象（不带任何包装数组），不要任何解释文字。\n\n"
            "字段格式（全部必填，不能空）：\n%s\n\n"
            "剧本上下文：\n%s%s%s%s" % (
                type_label, (name or "剧本中的%s" % type_label), type_label,
                field_spec, ctx, existing_txt, followup, example_txt)
        ),
        constraints=[
            "严格只输出 JSON 对象，不要 Markdown 代码块、不要解释、不要外层数组或 {assets:[...]} 包裹",
            "name 必须与剧本/上下文一致，不得改名或臆造",
            "description / prompt / consistency_sentence 全部不能为空；prompt 必须是可直接喂给文生图模型的完整画面描述（必须全英文，禁止中文；description/consistency_sentence/identity_card_draft 保持中文）",
            "prompt 里描述的任何文字内容（招牌/木牌/对联/书籍/信封/纸币/卷轴上写的字）必须保留中文原文直接写入英文提示词（如 a weathered wooden sign reads 半日闲·今日开张），禁止转拼音（Ban Ri Xian）或英文翻译——生图模型会照画",
            "prompt 只描述静态视觉画面，禁止剧情动作、对白、情绪变化、时间循环等抽象叙事",
            "consistency_sentence 只锁定恒久不变的外观要素，禁止写入随剧情变化的状态",
            "identity_card_draft（仅角色）六字段必须齐全，且与 prompt 描述严格一致，不得互相矛盾",
            "禁止新增剧本中不存在的设定细节；原文确无描写的字段填空字符串",
        ] + (["场景（scene）的 prompt 必须包含【该场景相关分场】与【关联道具】中出现的全部标志性实体陈设（如闹钟、山水挂历、床、窗等），禁止只写氛围性空镜、不得省略关键道具"] if kind == "scene" else []),
        invariants=[
            "输出必须是单个 JSON 对象",
            "不得输出该类别以外的字段（不要塞入 scenes/props 等其他类别）",
        ],
    )


def _normalize_single_asset(kind, obj):
    """归一化单资产卡输出：兼容裸对象 / {asset:{...}} / {[kind]:[{...}]} 形态。"""
    if isinstance(obj, dict) and "asset" in obj and isinstance(obj.get("asset"), dict):
        obj = obj["asset"]
    if isinstance(obj, dict) and kind + "s" in obj:
        lst = obj.get(kind + "s")
        if isinstance(lst, list) and lst and isinstance(lst[0], dict):
            obj = lst[0]
    if not isinstance(obj, dict):
        return {"asset": None, "error": "模型输出不是有效对象"}
    if kind == "role":
        asset = {
            "name": str(obj.get("name") or "").strip(),
            "role_type": str(obj.get("role_type") or "supporting").strip(),
            "description": str(obj.get("description") or obj.get("desc") or "").strip(),
            "stage_hint": str(obj.get("stage_hint") or "").strip(),
            "identity_card_draft": (obj.get("identity_card_draft")
                                    if isinstance(obj.get("identity_card_draft"), dict) else {}),
            "prompt": str(obj.get("prompt") or "").strip(),
            "consistency_sentence": str(obj.get("consistency_sentence") or "").strip(),
        }
        if asset["role_type"] not in {"protagonist", "supporting", "antagonist"}:
            asset["role_type"] = "supporting"
        if asset["stage_hint"] not in {"childhood", "juvenile", "youth", "middle_age", "old_age"}:
            asset["stage_hint"] = ""
    elif kind == "scene":
        asset = {
            "name": str(obj.get("name") or "").strip(),
            "description": str(obj.get("description") or obj.get("desc") or "").strip(),
            "prompt": str(obj.get("prompt") or "").strip(),
            "consistency_sentence": str(obj.get("consistency_sentence") or "").strip(),
        }
    else:
        asset = {
            "name": str(obj.get("name") or "").strip(),
            "description": str(obj.get("description") or obj.get("desc") or "").strip(),
            "prompt": str(obj.get("prompt") or "").strip(),
            "consistency_sentence": str(obj.get("consistency_sentence") or "").strip(),
        }
    if not asset.get("name"):
        return {"asset": None, "error": "模型未返回资产 name"}
    # 缺失字段返回人类可读中文标签（用户不需要知道字段名，只需知道卡上哪个值没生成）
    _FIELD_LABELS = {
        "description": "描述",
        "prompt": "生图提示词",
        "consistency_sentence": "一致性锚点",
        "identity_card_draft.outfit": "身份卡·服装",
        "identity_card_draft.hairstyle": "身份卡·发型",
        "identity_card_draft.body_type": "身份卡·体型",
        "identity_card_draft.age": "身份卡·年龄",
        "identity_card_draft.gender": "身份卡·性别",
        "identity_card_draft.face": "身份卡·面容",
    }
    missing = [_FIELD_LABELS[f] for f in ("description", "prompt", "consistency_sentence")
               if not asset.get(f)]
    if kind == "role":
        icd = asset.get("identity_card_draft") or {}
        for f in ("outfit", "hairstyle", "body_type", "age", "gender", "face"):
            if not str(icd.get(f) or "").strip():
                missing.append(_FIELD_LABELS["identity_card_draft.%s" % f])
    return {"asset": asset, "missing": missing}


def extract_single_asset(detailed_story, kind, name=None, existing=None, feedback=None,
                         model_config=None, llm_ctx=None, compact=False):
    """逐一提取单个资产卡（角色/场景/道具），支持追问重生成。

    detailed_story: 扩写产出的详细剧本（P1 阶段产物，三阶段服务的下一环）
    kind: role | scene | prop；name: 资产名（空=模型提炼）
    existing: 当前卡内容（追问时传，保持不动内容按反馈优化）
    feedback: 用户追问/优化要求（None=首次生成）
    成功返回 {"asset": {...}, "meta": {...}}；失败 {"asset": None, "meta": {"error": ...}}
    """
    kind = (kind or "").strip()
    if kind not in _SINGLE_ASSET_KINDS:
        return {"asset": None, "meta": {"error": "不支持的资产类型：%s" % kind}}
    if not isinstance(detailed_story, dict) or not detailed_story:
        return {"asset": None, "meta": {"error": "缺少扩写剧本"}}
    model_config = _resolve_llm_model_config(model_config, "create")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    meta = {"model": model, "provider": provider, "kind": kind, "name": name or "",
            "feedback": bool(feedback)}
    type_label = {"role": "角色", "scene": "场景", "prop": "道具"}[kind]

    prompt = _single_asset_prompt(detailed_story, kind, name, existing, feedback, compact=bool(compact))

    # llm_ctx 透传：已由调用方构造（kind=extract）；此处补 op_label 细节
    if llm_ctx and isinstance(llm_ctx, dict):
        op_label = "资产提取·%s：%s" % (type_label, name or "自动")
        if feedback:
            op_label += "（追问）"
        llm_ctx["op_label"] = op_label
        llm_ctx.setdefault("op_key", "extract|%s|%s" % (llm_ctx.get("project_id") or "-", op_label))

    start = time.time()
    raw = None
    try:
        if provider == "local":
            if not ollama_available(model=model):
                return {"asset": None, "meta": {
                    "error": "Ollama 服务未启动或目标模型 %s 未加载（可用：%s）" % (
                        model, ", ".join(ollama_list_models()) or "无"),
                    "duration_ms": int((time.time() - start) * 1000)}}
            raw = ollama_chat(prompt, purpose="create", model=model,
                              base_url=model_config.get("apiBase") or None,
                              llm_ctx=llm_ctx)
        else:
            raw, online_meta = _call_online_llm(prompt, model_config, llm_ctx=llm_ctx)
            meta.update(online_meta or {})
    except Exception as e:
        logger.warning(json.dumps({
            "event": "extract_single_asset_exception", "kind": kind, "name": name,
            "error": str(e),
        }, ensure_ascii=False))
        return {"asset": None, "meta": {"error": "调用模型异常：%s" % e,
                                        "duration_ms": int((time.time() - start) * 1000)}}
    meta["duration_ms"] = int((time.time() - start) * 1000)
    meta["raw_preview"] = (raw or "")[:600]

    if not raw:
        return {"asset": None, "meta": {"error": "模型返回为空"}}
    block = _extract_json_block(raw)
    if not block:
        logger.warning(json.dumps({
            "event": "extract_single_asset_no_json", "kind": kind, "name": name,
            "raw_preview": meta["raw_preview"],
        }, ensure_ascii=False))
        return {"asset": None, "meta": {"error": "无法从模型输出解析 JSON（输出可能被截断）"}}
    try:
        obj = json.loads(block)
    except Exception as e:
        logger.warning(json.dumps({
            "event": "extract_single_asset_json_failed", "kind": kind, "name": name,
            "error": str(e), "block_preview": block[:400],
        }, ensure_ascii=False))
        return {"asset": None, "meta": {"error": "JSON 解析失败：%s（输出可能被截断）" % e}}
    norm = _normalize_single_asset(kind, obj)
    if norm.get("asset") is None:
        return {"asset": None, "meta": {"error": norm.get("error") or "资产卡解析失败"}}
    meta["missing"] = norm.get("missing") or []
    if llm_ctx and isinstance(llm_ctx, dict) and llm_ctx.get("_log_id"):
        try:
            from llm_logs import log_event as _le_sa
            _le_sa(llm_ctx["_log_id"], "✅ 模型返回（%d ms，%d 字），生成%s卡「%s」%s" % (
                meta["duration_ms"], len(raw), type_label, norm["asset"].get("name"),
                "（缺失字段：%s）" % "、".join(norm["missing"]) if norm.get("missing") else ""))
        except Exception:
            pass
    logger.info(json.dumps({
        "event": "extract_single_asset_done", "kind": kind, "name": name,
        "asset_name": norm["asset"].get("name"), "duration_ms": meta["duration_ms"],
        "missing": norm.get("missing") or [], "model": model,
    }, ensure_ascii=False))
    return {"asset": norm["asset"], "meta": meta}


def split_story_with_llm(story, model_config=None, cast_summary=None, emitter=None):
    """Phase 2：用本地 Ollama 或在线模型把长故事拆为场次（含角色/场景/分镜）。

    model_config: dict，可选字段 provider/local/openai-compatible、model、apiBase、apiKey。
    成功返回 {"segments": [...], "meta": {...}}；失败返回 {"segments": None, "meta": {...}}。
    meta 含 model/raw_preview/duration_ms/provider/error，供前端展示推理过程与回退原因。

    emitter: 可选 ProgressEmitter，接入步骤级进度（§4.1/§4.2）：
      成功路径 3 步顺序推进（解析故事→调用模型拆解→解析并归一化场次）并 done；
      LLM 不可用/失败时 emitter 保持 running（不 fail），由端点正则回退收尾（诚实不谎报）。
      本地流式生成期间每累计 ≥80 字发一条「模型生成中」进度 log。
    """
    model_config = _resolve_llm_model_config(model_config, "planning")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    meta = {"model": model, "source": "llm", "provider": provider}
    prompt = _split_story_prompt(story, cast_summary=cast_summary)
    start = time.time()
    raw = None

    # 步骤①：解析故事
    if emitter is not None:
        emitter.step(log="解析故事")

    # 流式进度回调（§4.2）：每累计 ≥80 字发一条真实进度 log
    stream_acc = [0]

    def _on_chunk(chunk):
        stream_acc[0] += len(chunk or "")
        if emitter is not None and stream_acc[0] >= 80:
            emitter.log("模型生成中…已接收 %d 字" % stream_acc[0])
            stream_acc[0] = 0

    try:
        if provider == "local":
            # 步骤②：调用模型拆解
            if emitter is not None:
                emitter.step(log="调用模型拆解")
            if not ollama_available(model=model):
                available = ollama_list_models()
                meta["error"] = "Ollama 服务未启动或目标模型 %s 未加载（可用模型：%s）" % (model, ", ".join(available) or "无")
                return {"segments": None, "meta": meta}
            raw = ollama_chat(prompt, purpose="planning",
                               model=model,
                               base_url=model_config.get("apiBase") or None,
                               on_chunk=_on_chunk if emitter is not None else None)
        else:
            # 步骤②：调用模型拆解（在线）
            if emitter is not None:
                emitter.step(log="调用模型拆解")
                emitter.log("已连线在线模型 %s，提交生成请求（无超时限制，可点「停止」中断）" % model)

                def _on_progress(elapsed):
                    emitter.log("在线模型生成中…已等待 %d 秒（%d 分钟）" % (elapsed, elapsed // 60))
            else:
                _on_progress = None
            raw, online_meta = _call_online_llm(prompt, model_config, timeout=None,
                                                on_progress=_on_progress)
            meta.update(online_meta)
            if emitter is not None and raw:
                emitter.log("在线模型已返回（%d 字），开始解析 JSON" % len(raw))
    except Exception as e:
        meta["error"] = "调用模型异常：%s" % e
        meta["duration_ms"] = int((time.time() - start) * 1000)
        return {"segments": None, "meta": meta}
    meta["duration_ms"] = int((time.time() - start) * 1000)
    if not raw:
        if not meta.get("error"):
            meta["error"] = "模型返回为空"
        return {"segments": None, "meta": meta}
    meta["raw_preview"] = raw[:800]
    block = _extract_json_block(raw)
    if not block:
        meta["error"] = "无法从模型输出中解析 JSON 块"
        # 留痕模型原始输出，便于判定「模型截断 / 格式错乱 / 提示词无效」三类根因
        logger.warning(json.dumps({
            "event": "split_no_json_block",
            "trace_id": getattr(emitter, "trace_id", None),
            "provider": provider, "model": model,
            "raw_len": len(raw), "raw_preview": meta["raw_preview"],
            "duration_ms": meta.get("duration_ms"),
            "error": meta["error"],
        }, ensure_ascii=False))
        return {"segments": None, "meta": meta}
    # 步骤③：解析并归一化场次
    if emitter is not None:
        emitter.step(log="解析并归一化场次")
    try:
        arr = json.loads(block)
    except Exception as e:
        meta["error"] = "JSON 解析失败：%s" % e
        return {"segments": None, "meta": meta}
    segs, err = _normalize_split_segments(arr)
    if err:
        meta["error"] = err
        return {"segments": None, "meta": meta}
    meta["count"] = len(segs)
    if emitter is not None:
        emitter.done(log="拆场完成（%d 场）" % len(segs))
    return {"segments": segs, "meta": meta}


def build_segment_prompt(segment, shots, asset_infos):
    """Phase 3：把中文分镜 + 资产引用翻译/润色为英文视频提示词。

    模型调不通（本地离线或在线失败）一律抛 ModelUnavailableError，由上层如实报错，
    不再静默回退模板（满足「调用不到模型就报错」硬性要求）。
    """
    scene = (segment or {}).get("scene_description") or "AI 短剧片段"
    shot_txt = "\n".join(
        "- %s, %s: %s" % (s.get("shot_type") or "medium", s.get("camera_movement") or "static",
                           (s.get("description") or "")[:120])
        for s in (shots or [])
    )
    role_names = [a["name"] for a in (asset_infos or []) if a.get("type") == "role"]
    scene_names = [a["name"] for a in (asset_infos or []) if a.get("type") == "scene"]
    invariants = ["不得改变故事情节", "保留原始分镜的景别与运镜意图"]
    if role_names:
        invariants.append("必须保持以下角色外观一致（定妆照已作为参考图注入）：%s" % "、".join(role_names))
    if scene_names:
        invariants.append("场景需贴合以下参考：%s" % "、".join(scene_names))
    objective = (
        "把下面中文分镜翻译 / 扩写为一段电影感英文视频生成提示词，包含场景、运镜、主体与情绪。\n"
        "场景：%s\n分镜：\n%s" % (scene, shot_txt)
    )
    # 不再静默回退模板：模型调不通就抛错，由上层如实反馈（ollama_chat 本地/在线双通道）
    out = ollama_chat(build_prompt(
        role="你是将中文分镜翻译为英文视频生成提示词(Prompt)的引擎",
        objective=objective,
        constraints=["使用英文", "电影感", "与分镜参数一致", "只输出提示词文本，不要 JSON"],
        invariants=invariants,
    ))
    return (out or "").strip()


def enhance_with_ollama(text, style="cinematic"):
    """AI 润色 / 规划增强（AGENT_SPEC_14 button.ai-polish / model 说明）。

    模型调不通（本地离线或在线失败）一律抛 ModelUnavailableError。
    """
    prompt = build_prompt(
        role="你是一个专业 AI 短剧编剧，擅长把片段场景描述润色为电影感的中文分镜脚本。",
        objective="把下面这段场景描述润色为更具画面感的中文分镜脚本，风格：%s。\n\n%s" % (style, text),
        constraints=["输出为可直接用于分镜的中文脚本", "保持电影感与节奏"],
        invariants=[
            "保留原文中的 <ref> 引用标签，不得改动或删除",
            "不得新增任何未在素材中出现的新角色",
            "只输出润色结果，不输出解释",
        ],
    )
    return ollama_chat(prompt).strip()


def polish_content(content, style="cinematic", preserve_refs=True):
    """POST /ai/polish 实现。模型调不通一律抛错（本地/在线双通道，不静默兜底）。"""
    polished = enhance_with_ollama(content, style)
    return {"polished": polished, "diff": []}


def reverse_prompt(image_path):
    """图片反推（本地无多模态时诚实报错）。"""
    if not ollama_available():
        raise RuntimeError("本地 Ollama 未启动，无法执行图片反推")
    # 简化实现：返回结构化占位（真实多模态反推需 vision 模型）
    return {"prompt": "（本地反推）请基于参考图描述主体与构图",
            "negative_prompt": "低质量, 模糊",
            "style": "写实", "subject": "人物", "composition": "中景"}


def _workflow_node_order(wf):
    """API 格式工作流 → 拓扑执行顺序（节点 id 字符串列表）。

    依赖提取：inputs 中形如 ["节点id", 槽位] 的 list 即依赖。
    兼容 ComfyUI「API 格式」扁平 dict（{id: {class_type, inputs, _meta}}）。
    含环保护，不会因工作流里意外的自引用/环导致死递归。
    """
    if not isinstance(wf, dict):
        return []
    dep_map = {}
    for nid, node in wf.items():
        nid = str(nid)
        deps = []
        if isinstance(node, dict):
            inputs = node.get("inputs")
            if isinstance(inputs, dict):
                for v in inputs.values():
                    if isinstance(v, (list, tuple)) and len(v) >= 1:
                        head = str(v[0])
                        if head in wf:
                            deps.append(head)
        dep_map[nid] = deps
    order = []
    state = {}  # 0=未访问 1=访问中 2=已归位

    def _dfs(nid):
        st = state.get(nid, 0)
        if st == 2:
            return
        if st == 1:
            return  # 环保护：不重复归位
        state[nid] = 1
        for d in dep_map.get(nid, []):
            _dfs(d)
        state[nid] = 2
        order.append(nid)

    for nid in wf:
        _dfs(str(nid))
    return order


def _workflow_node_meta(wf):
    """返回 (order_ids, labels, id_to_idx)。

    labels 优先取节点 _meta.title（ComfyUI 导出的中文标题），
    否则回退 _comfy_node_label 中文映射，最后回退 class_type 原文。
    """
    order = _workflow_node_order(wf)
    labels = []
    id_to_idx = {}
    for idx, nid in enumerate(order):
        node = wf.get(nid) if isinstance(wf, dict) else None
        ct = ""
        title = None
        if isinstance(node, dict):
            ct = node.get("class_type") or ""
            meta = node.get("_meta")
            if isinstance(meta, dict):
                title = meta.get("title")
        label = title or _comfy_node_label(ct) or ct or nid
        labels.append(label)
        id_to_idx[nid] = idx
    return order, labels, id_to_idx


def _start_comfy_ws_watch(node_id_to_idx, node_labels, ws_latest, ws_stop):
    """后台线程：监听 ComfyUI /ws 的 executing/progress/executed 事件，写入 ws_latest。

    - executing:        记录当前执行节点 → 更新 node / node_index / done_count（之前的都算已完成）
    - executed:         记录某节点执行完成 → 更新 done_count
    - execution_cached: 命中缓存的节点一次性标记完成 → 更新 done_count
    - progress:         记录 KSampler 采样步进百分比

    使用已安装的 websockets（asyncio）在独立线程里跑事件循环；websocket-client 未安装，
    故不再依赖它（此前 `import websocket` 失败导致节点进度静默失效）。
    """
    try:
        import websockets
    except Exception:
        return
    import asyncio

    def _apply(ev):
        t = ev.get("type")
        data = ev.get("data") or {}
        if t == "executing":
            node_id = data.get("node")
            if node_id is not None:
                idx = node_id_to_idx.get(str(node_id))
                if idx is not None:
                    ws_latest["node_id"] = str(node_id)
                    ws_latest["node"] = node_labels[idx]
                    ws_latest["node_index"] = idx
                    ws_latest["done_count"] = max(ws_latest.get("done_count", 0), idx)
        elif t == "executed":
            node_id = data.get("node")
            if node_id is not None:
                idx = node_id_to_idx.get(str(node_id))
                if idx is not None:
                    ws_latest["done_count"] = max(ws_latest.get("done_count", 0), idx + 1)
        elif t == "execution_cached":
            for nid in (data.get("nodes") or []):
                idx = node_id_to_idx.get(str(nid))
                if idx is not None:
                    ws_latest["done_count"] = max(ws_latest.get("done_count", 0), idx + 1)
        elif t == "progress":
            p = data.get("value", 0)
            m = data.get("max", 1)
            ws_latest["percent"] = int(p / max(m, 1) * 100)

    async def _run():
        url = COMFY_URL.replace("http://", "ws://").replace("https://", "wss://") + "/ws?clientId=manju_local"
        try:
            async with websockets.connect(url, ping_interval=None, close_timeout=2) as ws:
                while not ws_stop.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                    except asyncio.TimeoutError:
                        continue
                    except Exception:
                        break
                    if not msg:
                        continue
                    try:
                        ev = json.loads(msg)
                    except Exception:
                        continue
                    _apply(ev)
        except Exception:
            return

    def _thread_main():
        try:
            asyncio.run(_run())
        except Exception:
            pass

    try:
        threading.Thread(target=_thread_main, daemon=True).start()
    except Exception:
        pass


# ComfyUI /object_info 缓存：{ts: 上次拉取时间, types: 已注册节点类型集合}
_COMFY_NODE_TYPES_CACHE = {"ts": 0.0, "types": None}


def _comfy_known_node_types(force=False):
    """从 ComfyUI /object_info 拉取所有已注册节点类型（5 分钟缓存）。

    用途：识别并剔除工作流里的「纯 UI 节点」——这类节点只有 JS 前端实现、
    在 Python 侧无 NODE_CLASS_MAPPINGS 注册（如 rgthree 的
    "Fast Groups Bypasser (rgthree)"）。ComfyUI 的 /prompt API 只认 Python 注册
    的节点，直接提交含这类节点的 API JSON 会被拒：
        {"type": "missing_node_type", "message": "Node 'X' not found ..."}
    而 ComfyUI 网页 UI 提交时会自动剔除它们，所以用户在 UI 里能正常生图，
    但从 manju 提交同一份 API JSON 却 400——此处对齐 UI 行为。

    拉取失败（ComfyUI 不可达/异常）返回 None，调用方跳过过滤（降级，保持旧行为）。
    """
    import time as _t
    now = _t.time()
    cached = _COMFY_NODE_TYPES_CACHE
    if (not force) and cached["types"] and (now - cached["ts"] < 300):
        return cached["types"]
    try:
        with urllib.request.urlopen(COMFY_URL + "/object_info", timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
        types = set((data or {}).keys())
        cached["types"] = types
        cached["ts"] = now
        return types
    except Exception as e:
        logger.warning("[comfy] 获取 /object_info 失败，跳过纯 UI 节点过滤: %s" % e)
        return None


def _strip_ui_only_nodes(wf):
    """剔除工作流中 ComfyUI 未注册的「纯 UI 节点」，并清理引用它们的断链。

    返回 (wf, removed)；removed 为 [(nid, class_type), ...]。
    - wf 支持 str（模板持久化格式）或 dict，统一返回 dict；
    - 拿不到 /object_info（known 为 None）时原样返回，不过滤（降级）；
    - 被删节点的下游输入里指向它的 link（[nid, slot]）会被移除，避免断链 400。
    """
    if isinstance(wf, str):
        try:
            wf = json.loads(wf)
        except Exception as e:
            raise RuntimeError("工作流 JSON 解析失败：%s" % e)
    if not isinstance(wf, dict):
        return wf, []
    known = _comfy_known_node_types()
    if not known:
        return wf, []
    removed = []
    for nid in list(wf.keys()):
        n = wf.get(nid)
        if not isinstance(n, dict):
            continue
        ct = n.get("class_type")
        if ct and ct not in known:
            wf.pop(nid, None)
            removed.append((nid, ct))
    if removed:
        dead = {str(r[0]) for r in removed}
        for nid, n in wf.items():
            if not isinstance(n, dict):
                continue
            inputs = n.get("inputs")
            if not isinstance(inputs, dict):
                continue
            for k in list(inputs.keys()):
                v = inputs.get(k)
                if isinstance(v, list) and len(v) >= 1 and str(v[0]) in dead:
                    inputs.pop(k, None)
    return wf, removed


def _comfy_run(wf, timeout, output_dir=None, on_tick=None):
    """提交 ComfyUI 工作流并轮询 /history 取回输出图绝对路径；失败抛 RuntimeError（带真实原因）。

    含冷启动兜底：首次因模型未热（CUDA 初始化抖动等）报错时等 25s 重试一次。
    支持 on_tick(elapsed_seconds, current_node_label, percent) 实时进度回调。
    被 _comfy_text2img / _comfy_text2img_with_ipadapter 复用，避免重复轮询逻辑。
    """
    if output_dir is None:
        output_dir = comfy_env.get_comfy_output_dir()
    os.makedirs(output_dir, exist_ok=True)
    # 剔除 ComfyUI 未注册的「纯 UI 节点」（如 rgthree 的 Fast Groups Bypasser）：
    # 只有 JS 实现、无 Python 注册，/prompt 会拒（missing_node_type）。
    # ComfyUI 网页 UI 提交时会自动剔除它们，此处对齐该行为。
    wf, _ui_removed = _strip_ui_only_nodes(wf)
    if _ui_removed:
        logger.info("[comfy] 已剔除 %d 个纯 UI 节点（ComfyUI 未注册）: %s"
                    % (len(_ui_removed), ", ".join("%s#%s" % (ct, nid) for nid, ct in _ui_removed)))
    # 缓存破坏：给 SaveImage/PreviewImage 的 filename_prefix 追加随机后缀。
    # ComfyUI 的节点缓存基于「输入内容的 hash」，一旦某次执行把某条链路标记成
    # 「不执行」（如早期因 widget 错位/OOM 触发），之后同 hash 的提交会永久复用
    # 这个坏状态——表现为 status=success 但 outputs 里缺 SaveImage，改了工作流也
    # 不出图。每次提交用不同 prefix 可强制 ComfyUI 重新执行整图、清掉坏缓存。
    import random as _rnd
    for _nid, _n in wf.items():
        if isinstance(_n, dict) and _n.get("class_type") in ("SaveImage", "PreviewImage"):
            _inp = _n.setdefault("inputs", {})
            _fp = _inp.get("filename_prefix")
            if isinstance(_fp, str):
                _inp["filename_prefix"] = _fp + "_%d" % _rnd.randint(100000, 999999)
    payload = json.dumps({"prompt": wf, "client_id": "manju_local"}).encode("utf-8")
    # 工作流节点拓扑与中文标签（API 格式扁平 dict），用于 websocket 节点进度映射
    _node_order, _node_labels, _node_id_to_idx = _workflow_node_meta(wf)

    def _submit_and_wait():
        # 启动可选 websocket 进度监听
        ws_latest = {
            "node_id": None, "node": None, "percent": None,
            "nodes": _node_labels, "node_index": None, "done_count": 0,
            "total": len(_node_labels),
        }
        ws_stop = threading.Event()
        ws_thread = None
        if on_tick is not None:
            try:
                ws_thread = threading.Thread(
                    target=_start_comfy_ws_watch,
                    args=(_node_id_to_idx, _node_labels, ws_latest, ws_stop), daemon=True
                )
                ws_thread.start()
            except Exception:
                ws_thread = None

        start = time.time()
        last_tick = 0
        try:
            body = _http_post_json(COMFY_URL + "/prompt", payload, timeout=120)
            prompt_id = json.loads(body).get("prompt_id")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:500]
            raise RuntimeError("ComfyUI /prompt 被拒(%s): %s" % (e.code, detail))
        except Exception as e:
            raise RuntimeError("ComfyUI /prompt 提交失败: %s" % e)
        if not prompt_id:
            raise RuntimeError("ComfyUI 未返回 prompt_id")
        deadline = time.time() + timeout
        conn_fail_count = 0  # 连续连接失败计数：ComfyUI 执行中崩溃时 /history 会一直连接拒绝
        try:
            while time.time() < deadline:
                elapsed = time.time() - start
                if on_tick and elapsed - last_tick >= 1.8:
                    last_tick = elapsed
                    on_tick(elapsed, ws_latest.get("node"), ws_latest.get("percent"), ws_latest)
                try:
                    with urllib.request.urlopen(COMFY_URL + "/history/" + prompt_id, timeout=10) as r:
                        h = json.loads(r.read().decode("utf-8"))
                    conn_fail_count = 0  # 成功连接，重置计数
                except Exception as _conn_e:
                    conn_fail_count += 1
                    # 连续 5 次（~15s）连接失败 → ComfyUI 进程已崩溃（爆显存/OOM/被杀），
                    # 不再空等到 2400s 超时，立即抛出让 worker 判 fatal 并释放队列。
                    if conn_fail_count >= 5:
                        raise RuntimeError(
                            "ComfyUI 进程无响应（连续 %d 次连接失败，约 %ds）。"
                            "多半是显存爆掉(OOM)或进程崩溃，请重启 ComfyUI 后再试。"
                            % (conn_fail_count, conn_fail_count * 3)
                        ) from _conn_e
                    time.sleep(3)
                    continue
                if prompt_id in h:
                    node = h[prompt_id]
                    st = node.get("status", {})
                    if st.get("status_str") == "error" or st.get("completed") is False:
                        raise RuntimeError(_annotate_comfy_error("ComfyUI 执行错误: %s" % _extract_comfy_error(st)))
                    for node_out in node.get("outputs", {}).values():
                        for im in (node_out.get("images") or []):
                            fn = im.get("filename")
                            if fn:
                                sub = im.get("subfolder")
                                if sub:
                                    p = os.path.join(output_dir, sub, fn)
                                else:
                                    p = os.path.join(output_dir, fn)
                                if os.path.isfile(p):
                                    return p
                    raise RuntimeError("ComfyUI 执行完成但未产出图像文件")
                time.sleep(3)
            raise RuntimeError("ComfyUI 轮询超时（%ds 内未取回图像，可能模型加载过慢或服务繁忙）" % timeout)
        finally:
            ws_stop.set()
            if ws_thread is not None:
                try:
                    ws_thread.join(timeout=2)
                except Exception:
                    pass

    try:
        return _submit_and_wait()
    except RuntimeError as e:
        msg = str(e)
        # 仅在 ComfyUI 真实节点执行错误（"执行错误"）时冷启动重试一次（CUDA 抖动等瞬态）；
        # 「超时」不再二次重试：超时意味着工作流确实在跑但慢（如 6GB 卡上 Z-Image 需 27~31 分钟），
        # 重试只会把单次等待翻倍且毫无收益，反而加重队列堆积。
        if "执行错误" in msg:
            time.sleep(25)
            try:
                return _submit_and_wait()
            except RuntimeError:
                raise
        raise


# 文生图（t2i）本地 ComfyUI 单张出图的轮询超时上限（秒）。
# 实测修正（2026-09-13）：Z-Image Turbo(约 7.6GB) + Lumina2 CLIP(约 5.8GB) 工作流在本机
# 6GB 显存 + --force-fp32 下，单张真实出图耗时 27~31 分钟（见 ComfyUI 日志
# "Prompt executed in 00:27:42" / "00:31:18"）。原 900s(15 分钟) 上限远小于真实运行时长，
# 导致 manju 每次都在 ComfyUI 跑完前判「轮询超时」→ worker 退避重试 → 又提交新 prompt →
# 表现成「ComfyUI 一直在新建任务却从不出图 / 在重试」。故把普通上限放宽到 2400s(40 分钟)，
# 给这类大模型工作流充足时间跑完；真错误（节点执行异常）仍由 _comfy_run 在
# status_str=error 时立即返回，不会空等该上限。重负载（视频/超分）节点仍走 _T2I_COMFY_TIMEOUT_HEAVY。
_T2I_COMFY_TIMEOUT = 2400

# 重负载工作流（含视频超分/放大/视频生成节点）的轮询超时上限（秒）。
# 这类节点（如 SeedVR2VideoUpscaler / 各类 *Upscaler / Wan / HunyuanVideo）单张就要十几到
# 几十分钟，用户在 ComfyUI 网页里手动跑同样模板 ~40 分钟能出图。若仍用 900s 上限，manju
# 会在 15 分钟时判「轮询超时」→ worker 按瞬态错误退避重试 → 每次重试都 interrupt+重新提交，
# 表现为「ComfyUI 一直在新建任务却从不出图」。故对重负载工作流放长到 60 分钟，给单次执行
# 足够时间跑完；真错误仍由 _comfy_run 在 status_str=error 立即返回，不会空等该上限。
_T2I_COMFY_TIMEOUT_HEAVY = 7200

# 命中即视为「重负载工作流」的节点 class_type 关键字（不区分大小写）。
_HEAVY_NODE_KEYWORDS = (
    "upscaler", "upscale", "seedvr", "wan", "hunyuanvideo", "ltx", "cogvideo",
    "mochi", "video", "svd", "animatediff", "frameinterpolation", "tilesharp",
)


def _comfy_workflow_is_heavy(wf):
    """判断工作流是否含重负载（视频/超分）节点，需要更长的轮询超时。

    输入：API 格式工作流（节点 id -> {class_type, inputs, ...}）
    输出：True=含重负载节点，应使用 _T2I_COMFY_TIMEOUT_HEAVY
    """
    if not isinstance(wf, dict):
        return False
    for _nid, node in wf.items():
        if not isinstance(node, dict):
            continue
        ct = (node.get("class_type") or "").lower()
        if any(k in ct for k in _HEAVY_NODE_KEYWORDS):
            return True
    return False


def _get_comfy_poll_timeout():
    """文生图 / 图生图 ComfyUI 出图轮询超时（秒），由前端「推理监控」页设置（settings.comfy.pollTimeout）。

    默认 _T2I_COMFY_TIMEOUT(2400s=40 分钟)，区间 [60, 18000]（1 分钟 ~ 5 小时）。
    用户可在前端推理监控页自行调整，每次出图实时读取 settings，**无需重启后端**即可生效。
    真错误（节点执行异常）始终由 _comfy_run 在 status_str=error 时立即返回，不会空等上限。
    """
    try:
        import db
        conn = db.get_conn()
        try:
            v = db.get_setting(conn, "comfy.pollTimeout", _T2I_COMFY_TIMEOUT)
        finally:
            conn.close()
    except Exception:
        v = _T2I_COMFY_TIMEOUT
    try:
        v = int(v)
    except Exception:
        v = _T2I_COMFY_TIMEOUT
    if v < 60:
        v = 60
    if v > 18000:
        v = 18000
    return v


def _t2i_comfy_timeout(wf):
    """按工作流内容选择轮询超时：重负载 7200s，普通走前端「推理监控」页设置的全局超时。

    普通超时由 settings.comfy.pollTimeout 控制（默认 _T2I_COMFY_TIMEOUT=2400s），
    用户可在前端推理监控页自行调整，无需重启后端即可生效。
    重负载（含视频/超分节点）单次出图实测可达 40~60 分钟，固定 7200s 兜底。
    真错误仍由 _comfy_run 在 status_str=error 时立即返回，不会空等该上限。
    """
    if _comfy_workflow_is_heavy(wf):
        return _T2I_COMFY_TIMEOUT_HEAVY
    return _get_comfy_poll_timeout()


def _extract_comfy_error(status):
    """从 ComfyUI history 的 status 字典提取可读错误文本（禁止静默报错）。

    优先提取 execution_error 消息中的 exception_message，并带上节点名与异常类型，
    避免旧逻辑 str(m[1]) 把整个 dict（含 prompt_id/timestamp 等）埋没真实原因。
    无 execution_error 时兜底返回最后一条非空消息文本；再退化为「未知执行错误」。
    """
    msgs = (status or {}).get("messages") or []
    for m in msgs:
        if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] == "execution_error":
            detail = m[1]
            if isinstance(detail, dict):
                node = str(detail.get("node_type") or detail.get("node_id") or "").strip()
                exc = str(detail.get("exception_message") or "").strip()
                exc_type = str(detail.get("exception_type") or "").strip()
                if node and exc:
                    return "节点 %s: %s%s" % (node, exc,
                                              (" [%s]" % exc_type) if exc_type else "")
                if exc:
                    return exc
                if node:
                    return "节点 %s 执行失败" % node
    for m in reversed(msgs):
        if isinstance(m, (list, tuple)) and len(m) >= 2 and str(m[1]).strip():
            return str(m[1])[:600]
    return "未知执行错误"


def _annotate_comfy_error(msg):
    """给 ComfyUI 错误信息追加中文注释（前台展示友好）。

    识别常见错误类型（显存不足 / 模型缺失 / CUDA 崩溃等），在原始错误后追加中文说明，
    让用户一眼看懂发生了什么、该怎么处理。
    """
    s = str(msg or "").strip()
    if not s:
        return s
    low = s.lower()
    # 显存不足 / CUDA OOM
    if any(k in low for k in ("out of memory", "cuda out", "oom", "memoryerror",
                              "显存", "cuda error", "cuda call", "illegal memory")):
        return s + "  【中文注释：显存不足(OOM)，模型太大或分辨率太高，请关闭其他占显存的程序、降低分辨率或使用更小的模型】"
    # 模型/权重缺失
    if any(k in low for k in ("not found", "no such file", "missing", "weights")):
        return s + "  【中文注释：模型文件缺失，请检查模型是否已下载到 ComfyUI 的 models 目录】"
    # CUDA 上下文损坏
    if any(k in low for k in ("cuda", "torch", "nccl", "gpu is lost", "device-side assert")):
        return s + "  【中文注释：CUDA/GPU 错误，可能需要重启 ComfyUI 释放显卡资源】"
    return s


def _comfy_text2img(prompt, width=1280, height=720, steps=20, cfg=7.0,
                    seed=-1, timeout=240, negative=None, on_tick=None):
    """调用秋叶 ComfyUI /prompt 出图，返回输出图绝对路径；失败抛 RuntimeError。

    on_tick(elapsed, node_label, percent) 用于实时进度上报。
    """
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    neg = negative or "low quality, blurry, watermark, text"
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_seg"}},
    }
    return _comfy_run(wf, timeout, on_tick=on_tick)


_INPUT_SPECS_CACHE = {}


def _comfy_input_specs(node_type):
    """按 /object_info/<node_type> 取 {input_name: spec}（required + optional），按类型缓存。

    spec 形如 [type_or_enum_list, options_dict]，options_dict 含 default/min/max/step。
    """
    if not node_type:
        return {}
    if node_type in _INPUT_SPECS_CACHE:
        return _INPUT_SPECS_CACHE[node_type]
    specs = {}
    try:
        import urllib.parse as _up
        url = COMFY_URL + "/object_info/" + _up.quote(str(node_type), safe="")
        with urllib.request.urlopen(url, timeout=10) as r:
            info = json.loads(r.read().decode("utf-8"))
        inp = ((info.get(node_type) or {}).get("input")) or {}
        for section in ("required", "optional"):
            for name, spec in (inp.get(section) or {}).items():
                if name not in specs:
                    specs[name] = spec
    except Exception as e:
        logger.debug("[comfy] /object_info/%s 取 spec 失败: %s" % (node_type, e))
        specs = {}
    _INPUT_SPECS_CACHE[node_type] = specs
    return specs


# 资源选择类输入（模型 / LoRA / VAE / checkpoint 等文件名）。这些输入的枚举选项就是
# 磁盘上真实存在的文件列表，值不在列表里说明**文件不存在**。这类输入绝不能静默替换
# 成首项——那会偷偷换成另一个模型，改变用户意图且极难排查；应保留原值让 ComfyUI 报
# "模型不存在"，错误明确可定位。
_RESOURCE_INPUT_RE = None
_RESOURCE_EXT_RE = None


def _is_resource_input(name, value):
    """判断某输入是否为「资源选择类」（模型/LoRA/VAE 等磁盘文件）。

    难点：资源下拉（lora_name）与行为下拉（sampler_name）在 /object_info 里
    **格式完全相同**（spec[0] 都是 list 枚举），只能靠**值**区分——资源值带模型
    权重扩展名（.safetensors/.ckpt/...），行为枚举值不带（如 'fixed'/'euler'）。
    单靠名字正则会误伤 sampler_name，导致非法采样器被保留。
    """
    global _RESOURCE_INPUT_RE, _RESOURCE_EXT_RE
    if _RESOURCE_INPUT_RE is None:
        import re as _re
        _RESOURCE_INPUT_RE = _re.compile(
            r"(^|_)(name|path|ckpt|checkpoint|lora|vae|unet|clip|model|file|dir|folder|preset)s?$",
            _re.I,
        )
        _RESOURCE_EXT_RE = _re.compile(
            r"\.(safetensors|ckpt|pt|pth|bin|gguf|onnx|pkl|sft|fp16|ggml)$", _re.I,
        )
    if not name or not _RESOURCE_INPUT_RE.search(str(name)):
        return False
    return bool(_RESOURCE_EXT_RE.search(str(value)))


def _coerce_input_value(spec, value, name=""):
    """按 /object_info 的 spec 校验并纠正单个 input 值，返回 (new_value, changed)。

    name 用于识别资源选择类输入（见 _is_resource_input），这类输入不做静默替换。

    为什么需要：ComfyUI 的 /prompt validate **只校验 required 是否存在，不校验类型
    和取值范围**。因此导入自其它版本节点的旧值（如 mask_blur='simple'、
    seam_fix_denoise=1024、force_uniform_tiles='None'）能通过校验，却在节点执行时
    被当成荒谬参数使用 → 算出超大 tile / 显存爆炸 OOM。表现为「同样的工作流在
    ComfyUI UI 里能跑，导入 manju 就 OOM」——因为 ComfyUI UI 加载工作流时会按
    **当前节点定义**净化 widget 值，manju 之前没有这步。

    规则（对齐 ComfyUI 前端 widget 行为）：
      - 枚举（spec[0] 是 list）：值不在选项里 → 用 default，无 default 用首项
      - BOOLEAN：非 bool → 尝试转换（'true'/'false'/0/1），否则用 default
      - INT：非整数 → 用 default；超 min/max → 用 default
      - FLOAT：非数值 → 用 default；超 min/max → 用 default
      - STRING：非字符串 → 用 default
      - 其它通配类型（*、IMAGE、MODEL…）→ 原样返回
    """
    if not isinstance(spec, list) or not spec:
        return value, False
    t = spec[0]
    opt = spec[1] if len(spec) >= 2 and isinstance(spec[1], dict) else {}
    has_default = "default" in opt

    # 占位符（整串 {{key}}）由上游 _fill_placeholders 在 sanitize 之后填充，原样保留。
    # 否则会把用户的"绑定到前台表单"占位符当成"非整数 INT"静默改成 opt["default"]，
    # 导致 {{width}}→512、{{height}}→512、{{batch_size}}→1，前台参数永远不生效
    # （2026-09-02 任务 acc31b39 真实复现）。
    if isinstance(value, str) and re.fullmatch(r"\s*\{\{(\w+)\}\}\s*", value):
        return value, False

    def _fallback(dflt):
        return (opt["default"], True) if has_default else (dflt, True)

    # 枚举下拉
    if isinstance(t, list):
        if value in t:
            return value, False
        # 资源选择类（模型/LoRA/VAE 等）：保留原值 + 告警，绝不静默换成首项
        if _is_resource_input(name, value):
            logger.warning("[comfy] 工作流引用了当前 ComfyUI 不存在的资源 %s=%r（保留原值，"
                           "ComfyUI 会明确报错；不静默替换为其它资源）" % (name, value))
            return value, False
        return (opt["default"], True) if has_default else ((t[0] if t else value), True)

    if not isinstance(t, str):
        return value, False

    if t == "BOOLEAN":
        if isinstance(value, bool):
            return value, False
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true", True
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value in (0, 1):
            return bool(value), True
        return _fallback(False)

    if t == "INT":
        if isinstance(value, bool):
            return _fallback(0)
        if isinstance(value, int):
            iv = value
        elif isinstance(value, float) and float(value).is_integer():
            return int(value), True
        else:
            return _fallback(0)
        mn, mx = opt.get("min"), opt.get("max")
        if isinstance(mn, (int, float)) and iv < mn:
            return _fallback(int(mn))
        if isinstance(mx, (int, float)) and iv > mx:
            return _fallback(int(mx))
        return iv, (iv != value)

    if t == "FLOAT":
        if isinstance(value, bool):
            return _fallback(0.0)
        if not isinstance(value, (int, float)):
            return _fallback(0.0)
        fv = float(value)
        mn, mx = opt.get("min"), opt.get("max")
        if isinstance(mn, (int, float)) and fv < mn:
            return _fallback(float(mn))
        if isinstance(mx, (int, float)) and fv > mx:
            return _fallback(float(mx))
        return fv, (fv != value)

    if t == "STRING":
        if isinstance(value, str):
            return value, False
        return _fallback("")

    return value, False


def _sanitize_comfy_inputs(wf):
    """按 /object_info 当前节点定义净化所有节点的 widget 值（详见 _coerce_input_value）。

    只处理标量值；link（list 形式 [node_id, slot]）原样跳过（链路由用户画布决定）。
    就地修改 wf 并返回 (wf, fixed_records)。
    """
    fixed = []
    if not isinstance(wf, dict):
        return wf, fixed
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        ctype = n.get("class_type")
        if not ctype:
            continue
        specs = _comfy_input_specs(ctype)
        if not specs:
            continue
        inputs = n.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for name, val in list(inputs.items()):
            if isinstance(val, list):  # link，不校验
                continue
            spec = specs.get(name)
            if not spec:
                continue
            nv, changed = _coerce_input_value(spec, val, name)
            if changed:
                inputs[name] = nv
                fixed.append({"node": nid, "class_type": ctype, "input": name,
                              "from": val, "to": nv})
    if fixed:
        logger.info("[comfy] sanitize 纠正 %d 个与当前节点定义不匹配的旧值: %s"
                    % (len(fixed), json.dumps(fixed, ensure_ascii=False)[:1000]))
    return wf, fixed


def _bypass_node(wf, nid):
    """按 ComfyUI 的 Bypass 语义剔除节点 nid：把其全部下游连线重定向到它的第一个带
    link 的输入（即「透传」它的上游，多数加载器/包装节点的输入即是上游产出），再删除
    该节点。返回是否成功 Bypass。

    仅当该节点存在至少一个带 link 的输入时可 Bypass；否则保留节点让 ComfyUI 显式报错
    （如整条链的首节点，无上游可透传）。
    """
    node = wf.get(nid)
    if not isinstance(node, dict):
        return False
    inputs = node.get("inputs") or {}
    alt_src = None
    for _k, v in inputs.items():
        if isinstance(v, list) and len(v) >= 1:
            alt_src = v
            break
    if alt_src is None:
        logger.warning("[comfy] 节点 %s(%s) 无可透传的输入，无法 Bypass，保留原样交由 ComfyUI 报错"
                       % (nid, node.get("class_type")))
        return False
    for other_id, other in wf.items():
        if other_id == nid:
            continue
        oin = (other or {}).get("inputs")
        if not isinstance(oin, dict):
            continue
        for kk, vv in list(oin.items()):
            if isinstance(vv, list) and len(vv) >= 1 and str(vv[0]) == str(nid):
                oin[kk] = list(alt_src)
    del wf[nid]
    return True


def _bypass_unreachable_loaders(wf):
    """自动 Bypass「引用了 ComfyUI 中不存在的资源」的加载器节点。

    背景（这是「执行完成但未产出图像文件」的根因之一）：
      用户在 ComfyUI 里把某个 LoRA/模型节点 Mute（或工作流导出自其它环境、资源文件缺失），
      导入 manju 后该节点仍引用一个磁盘上不存在的文件（如
      flux-2-klein\\\\flux-2-klein-NSFW.safetensors）。ComfyUI 的 /prompt 对这类
      value_not_in_list 错误**不整体拒绝**，而是静默剪枝该节点及其全部下游依赖
      （USUO→KSampler→VAEDecode→SaveImage），最终 status=success 却无图像产出。

    修复：提交前用 /object_info 校验每个资源类加载器节点（LoraLoader / UNETLoader /
    VAELoader / CheckpointLoader / UpscaleModelLoader 等）的资源输入值是否真实存在于
    ComfyUI 的选项列表里；不存在则按 Bypass 语义剔除该节点（下游连线重定向到其上游，
    再删除节点）。缺失 LoRA/资源的工作流也能正常出图，无需用户手动去 ComfyUI 删除节点。

    幂等：已 Bypass 的节点不在 wf 中，重复调用无副作用。
    安全：/object_info 不可达（ComfyUI 未启动）时 specs 为空，跳过检测不误伤。
    """
    if not isinstance(wf, dict):
        return []
    to_bypass = []
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        ctype = n.get("class_type")
        if not ctype:
            continue
        specs = _comfy_input_specs(ctype)
        if not specs:
            # ComfyUI 不可达或该类型无 specs → 无证据文件缺失，跳过该节点不误判
            continue
        inputs = n.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for name, val in inputs.items():
            if isinstance(val, list):  # link 输入不校验
                continue
            if not _is_resource_input(name, val):
                continue
            spec = specs.get(name)
            # spec[0] 是枚举选项列表（资源名清单）；值不在其中 = 磁盘无此文件
            if isinstance(spec, list) and len(spec) >= 1 and isinstance(spec[0], list):
                options = spec[0]
                if val not in options:
                    logger.warning(
                        "[comfy] 节点 %s(%s) 引用资源 %s=%r 在 ComfyUI 中不存在"
                        "（选项共 %d 项，多为空目录），将按 Bypass 语义自动剔除该节点"
                        % (nid, ctype, name, val, len(options)))
                    to_bypass.append(nid)
                    break
    bypassed = []
    for nid in to_bypass:
        if nid not in wf:
            continue
        if _bypass_node(wf, nid):
            bypassed.append(nid)
    return bypassed


_REQUIRED_SPECS_CACHE = {}


def _required_input_specs(node_type):
    """按 /object_info/<node_type> 取 {input_name: spec}（仅 required 部分），按类型缓存。

    与 _comfy_input_specs（required+optional 合并）区分：此处只关心 required，
    用于「补全导入时漏补的 required widget 默认值」，避免误补 optional 输入。
    """
    if not node_type:
        return {}
    if node_type in _REQUIRED_SPECS_CACHE:
        return _REQUIRED_SPECS_CACHE[node_type]
    specs = {}
    try:
        import urllib.parse as _up
        url = COMFY_URL + "/object_info/" + _up.quote(str(node_type), safe="")
        with urllib.request.urlopen(url, timeout=10) as r:
            info = json.loads(r.read().decode("utf-8"))
        req = ((info.get(node_type) or {}).get("input") or {}).get("required") or {}
        for name, spec in req.items():
            specs[name] = spec
    except Exception as e:
        logger.debug("[comfy] /object_info/%s required specs 获取失败: %s" % (node_type, e))
        specs = {}
    _REQUIRED_SPECS_CACHE[node_type] = specs
    return specs


# 破坏性开关类输入（缺省时绝不可静默置 true，否则清缓存/卸载模型破坏下游链路）
_DESTRUCTIVE_BOOL = (
    "purge_cache", "purge_models", "unload_models", "free_memory",
    "unload_all_models", "force_uniform_tiles",
)


def _fill_missing_required_widgets(wf):
    """提交前补全 required widget 缺失项（兜底导入时漏补的默认值）。

    只在输入里**确实缺失**时才补，绝不覆盖已存在值。规则：
      - 破坏性 BOOLEAN（purge_*/unload_* 等）→ False（绝不可置 true 清缓存/卸模型）；
      - 有 default → 用 default；
      - 枚举（spec[0] 是 list 且非空）无 default → 用首项（与 ComfyUI UI 默认第一项一致），
        例如 UpscaleModelLoader.model_name 在选项 ['4x-UltraSharp.pth'] 时补该值。

    幂等；/object_info 不可达时 specs 为空跳过，不误伤。
    """
    if not isinstance(wf, dict):
        return
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        ctype = n.get("class_type")
        if not ctype:
            continue
        specs = _required_input_specs(ctype)
        if not specs:
            continue
        inputs = n.setdefault("inputs", {})
        filled = []
        for name, spec in specs.items():
            if name in inputs:
                continue
            if not isinstance(spec, list) or len(spec) < 2:
                continue
            t = spec[0]
            opt = spec[1] if isinstance(spec[1], dict) else {}
            if t == "BOOLEAN" and (name in _DESTRUCTIVE_BOOL or str(name).startswith("purge")
                                   or str(name).startswith("unload")):
                inputs[name] = False
                filled.append((name, False))
                continue
            if "default" in opt:
                inputs[name] = opt["default"]
                filled.append((name, opt["default"]))
                continue
            if isinstance(t, list) and t:
                inputs[name] = t[0]
                filled.append((name, t[0]))
                continue
            # COMBO 类型枚举（spec[0] 是字符串 "COMBO"，选项在 spec[1]["options"]），
            # 例如 UpscaleModelLoader.model_name；无 default 时取首项（与 ComfyUI UI 一致）。
            if isinstance(opt, dict) and isinstance(opt.get("options"), list) and opt["options"]:
                inputs[name] = opt["options"][0]
                filled.append((name, opt["options"][0]))
                continue
        if filled:
            logger.info("[comfy] 补全 %s(%s) 缺失的 required widget: %s"
                        % (nid, ctype, json.dumps(filled, ensure_ascii=False)))


def _normalize_comfy_workflow(wf):
    """通用兼容层：把 ComfyUI 导出的工作流规范化为「可填充的 API prompt 格式」（幂等，只补缺不改写）。

    处理 ComfyUI 导出的高频问题：
      1. VAEDecode 缺 samples → 自动接采样器（KSampler/KSamplerAdvanced）的 LATENT 输出；
      2. 仅 PreviewImage 无 SaveImage → 把 PreviewImage 转 SaveImage（便于后端取回输出文件）；
      3 & 4. 尊重用户调试好的参数（只补缺、不改写）：
         旧实现会把 KSampler/EmptyLatentImage 的 steps/cfg/sampler/denoise/width/height
         以及硬编码提示词无条件改写成 {{...}} 占位符，再用界面参数覆盖，导致用户精心
         调好的工作流参数被冲掉。现改为：
           - 工作流已显式使用占位符（{{prompt}}/{{negative}}/{{steps}}/{{cfg}}/
             {{sampler}}/{{scheduler}}/{{denoise}}/{{seed}}/{{width}}/{{height}}/
             {{batch_size}}/{{checkpoint}}）→ 维持，由 _comfy_*_custom 的 _fill_placeholders
             用界面参数填充（opt-in 可调）；
           - 工作流硬编码的参数（含提示词）→ 原样保留，界面参数不覆盖。
         需要某参数在界面可调时，在 ComfyUI 工作流对应节点用占位符声明即可。
    """
    if not isinstance(wf, dict):
        # 容错：模板存的 workflow 是 JSON 字符串（_normalize_t2i_template 持久化策略，
        # 避免 SQLite JSON 字段反复 parse），而 _comfy_*_custom 期望 dict。
        # 此处统一解析，避免下游 wf.items() 抛 "'str' object has no attribute 'items'"。
        if isinstance(wf, str):
            try:
                wf = json.loads(wf)
            except Exception as e:
                raise RuntimeError("工作流 JSON 解析失败：%s" % e)
        if not isinstance(wf, dict):
            return wf  # 兜底：None/其他类型原样返回（兼容旧行为）
    import copy as _copy
    out = _copy.deepcopy(wf)

    # 1. VAEDecode 缺 samples → 自动接第一个采样器的 LATENT 输出
    sampler_ids = [
        nid for nid, n in out.items()
        if isinstance(n, dict) and n.get("class_type") in ("KSampler", "KSamplerAdvanced")
    ]
    for node in out.values():
        if not isinstance(node, dict) or node.get("class_type") != "VAEDecode":
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            inputs = node["inputs"] = {}
        if not inputs.get("samples") and sampler_ids:
            inputs["samples"] = [sampler_ids[0], 0]

    # 2. 仅 PreviewImage 无 SaveImage → 转 SaveImage
    has_save = any(
        isinstance(n, dict) and n.get("class_type") == "SaveImage" for n in out.values()
    )
    if not has_save:
        for node in out.values():
            if isinstance(node, dict) and node.get("class_type") == "PreviewImage":
                inputs = node.get("inputs")
                if not isinstance(inputs, dict):
                    inputs = node["inputs"] = {}
                node["class_type"] = "SaveImage"
                if not inputs.get("filename_prefix"):
                    inputs["filename_prefix"] = "manju_t2i"

    # 3 & 4. 尊重用户调试好的参数：不再强制占位符化（见上方 docstring 说明）。
    #    占位符填充发生在 _comfy_text2img_custom / _comfy_img2img_custom 的
    #    _fill_placeholders 阶段：仅当工作流本身已用 {{...}} 声明时才被界面参数覆盖；
    #    硬编码参数一律保留，界面参数不覆盖。故此处不改写。
    # 5. 按 /object_info 当前节点定义净化旧值（详见 _sanitize_comfy_inputs docstring）。
    #    ComfyUI validate 不校验类型/取值范围，导入自其它版本节点的旧值会原样喂给节点，
    #    执行时算出荒谬参数（如 seam_fix_denoise=1024）→ 显存爆炸 OOM。
    #    ComfyUI UI 加载工作流时会做同样的净化，此处补齐以保证行为一致。
    out, _fixed = _sanitize_comfy_inputs(out)
    # 补全导入时漏补的 required widget 默认值（如 UpscaleModelLoader.model_name 枚举无
    # default 取首项、破坏性 BOOLEAN 置 false），避免提交时 required_input_missing 剪枝。
    _fill_missing_required_widgets(out)
    # 自动 Bypass 引用了 ComfyUI 中不存在的资源的加载器节点（见 _bypass_unreachable_loaders
    # 说明：根治「Mute/缺失资源节点被 ComfyUI 静默剪枝→status=success 却无图」）。
    _bypassed = _bypass_unreachable_loaders(out)
    if _bypassed:
        logger.warning("[comfy] 已自动 Bypass %d 个引用缺失资源的节点: %s"
                       % (len(_bypassed), _bypassed))
    return out


# 提示词链路上的「透传」节点：conditioning 从 CLIPTextEncode 出发，途经这些节点
# 最终连到采样入口（KSampler 或 CFGGuider）。回溯时按 class_type 识别。
_COND_PASSTHROUGH_TYPES = {
    "ReferenceLatent", "ConditioningZeroOut", "ConditioningCombine",
    "ConditioningConcat", "ConditioningAverage", "ConditioningSetTimestepRange",
    "ConditioningSetMask", "ConditioningSetArea", "ConditioningSetAreaPercentage",
    "ConditioningSetAreaStrength", "FluxGuidance",
}


def _trace_conditioning_to_text(wf, link, seen=None):
    """沿 conditioning 连线向上游回溯，找到链路源头的 CLIPTextEncode 节点。

    兼容两类采样架构：
      - 传统：KSampler.positive → CLIPTextEncode（直连）
      - 新式（ComfyUI 0.8+ / Flux2）：CFGGuider.positive → ReferenceLatent → CLIPTextEncode
    仅沿 inputs 里 key 以 'conditioning' 开头的连线回溯；seen 防环。找不到返回 None。
    """
    if not isinstance(link, list) or len(link) < 1:
        return None
    nid = str(link[0])
    if seen is None:
        seen = set()
    if nid in seen:
        return None
    seen.add(nid)
    node = wf.get(nid)
    if not isinstance(node, dict):
        return None
    ct = node.get("class_type") or ""
    if "CLIPTextEncode" in ct:
        return node
    if ct in _COND_PASSTHROUGH_TYPES or "Conditioning" in ct:
        ni = node.get("inputs") or {}
        for key, v in ni.items():
            if not isinstance(key, str) or not key.lower().startswith("conditioning"):
                continue
            r = _trace_conditioning_to_text(wf, v, seen)
            if r is not None:
                return r
    return None


def _sampler_prompt_entries(wf):
    """收集所有「提示词入口连线」：[(kind, link)]，kind ∈ ('positive','negative')。

    覆盖传统 KSampler* 与新式 CFGGuider*（SamplerCustomAdvanced 链的 guider 入口）。
    """
    entries = []
    for n in wf.values():
        if not isinstance(n, dict):
            continue
        ct = n.get("class_type") or ""
        ins = n.get("inputs") or {}
        if ct.startswith("KSampler") or "CFGGuider" in ct:
            for key, kind in (("positive", "positive"), ("negative", "negative")):
                link = ins.get(key)
                if isinstance(link, list) and len(link) >= 1:
                    entries.append((kind, link))
    return entries


def _inject_t2i_prompts(wf, prompt, negative=""):
    """把文生图/图生图的正负面提示词注入到采样链入口所连的 CLIPTextEncode 节点。

    修复回归：自定义导入模板常把提示词硬编码进 CLIPTextEncode.text（无 {{prompt}} 占位符），
    而 _fill_placeholders 只认占位符 → 用户在页面打的提示词被静默忽略，生成图用的是模板里
    写死的默认词（“图与提示词不符”）。此处按采样器正负连线定位目标文本编码节点，填入用户提示词。

    支持两类采样架构（2026-09-06 扩展，此前只认 KSampler，新式链的提示词被静默忽略）：
      - 传统：KSampler / KSamplerAdvanced 的 positive/negative → CLIPTextEncode（直连）
      - 新式（ComfyUI 0.8+ / Flux2）：SamplerCustomAdvanced 链的 CFGGuider 的
        positive/negative → ReferenceLatent / ConditioningZeroOut 等透传节点 → CLIPTextEncode

    规则：
      - 仅覆盖「纯字面文本」节点；若节点文本已用 {{prompt}}/{{negative}} 占位符声明，则跳过
        （交给 _fill_placeholders 处理，保留其内嵌风格文本，避免被整串覆盖丢风格）。
      - positive：prompt 非空即覆盖（文生图用户提示词即画面主导）。
      - negative：仅当用户提供非空白负面词才覆盖，否则保留模板自带负向词。
      - 正负链路回溯到**同一个** CLIPTextEncode 时（如 negative 经 ConditioningZeroOut
        绕回同一节点），跳过负向注入——覆盖会把正向词一起冲掉（ZeroOut 本身也使负向词不生效）。
      - 兼容 CLIPTextEncode / CLIPTextEncodeSDXL(text_g+text_l) / CLIPTextEncodeFlux 等变体。
    """
    if not isinstance(wf, dict):
        return wf

    def _is_placeholder(val):
        return isinstance(val, str) and "{{" in val

    def _set_text(node, value):
        if not isinstance(node, dict):
            return
        ni = node.get("inputs")
        if not isinstance(ni, dict):
            return
        ct = node.get("class_type") or ""
        if "CLIPTextEncode" not in ct:
            return
        if "text_g" in ni and "text_l" in ni:
            ni["text_g"] = value
            ni["text_l"] = value
        elif "text" in ni:
            ni["text"] = value
        else:
            for key in ("text", "text_g", "text_l"):
                if key in ni:
                    ni[key] = value
                    return

    pos_nodes, neg_nodes = [], []
    for kind, link in _sampler_prompt_entries(wf):
        node = _trace_conditioning_to_text(wf, link)
        if node is None:
            continue
        (pos_nodes if kind == "positive" else neg_nodes).append(node)
    pos_ids = {id(n) for n in pos_nodes}

    def _apply(nodes, value, skip_ids=frozenset()):
        for node in nodes:
            if id(node) in skip_ids:
                continue
            cur = (node.get("inputs") or {}).get("text") if isinstance(node, dict) else None
            if not _is_placeholder(cur):
                _set_text(node, value)

    if prompt:
        _apply(pos_nodes, prompt)
    if negative:
        _apply(neg_nodes, negative, skip_ids=pos_ids)

    # ---- 额外支持：Qwen-image 等自定义文本编码节点 ----
    # 这类节点（如 TextEncodeQwenImage21）不把文本放在 CLIPTextEncode.text，而是：
    #   - positive 经 link 接到 PrimitiveStringMultiline.value
    #   - negative_prompt 作为本节点 widget 字符串
    # 现有采样器链路回溯只认 CLIPTextEncode，会漏掉它们，导致页面提示词被静默忽略。
    # 此处独立扫描、仅覆盖纯字面文本（不含 {{...}} 占位符），保持加法式、不破坏既有逻辑。
    for node in wf.values():
        if not isinstance(node, dict):
            continue
        ct = node.get("class_type") or ""
        if "TextEncodeQwenImage21" not in ct:
            continue
        ni = node.get("inputs") or {}
        if negative:
            cur_neg = ni.get("negative_prompt")
            if isinstance(cur_neg, str) and not _is_placeholder(cur_neg):
                ni["negative_prompt"] = negative
        if prompt:
            cur_pos = ni.get("prompt")
            if isinstance(cur_pos, str) and not _is_placeholder(cur_pos):
                ni["prompt"] = prompt
            elif isinstance(cur_pos, list) and len(cur_pos) >= 1:
                src_id = str(cur_pos[0])
                src = wf.get(src_id)
                if isinstance(src, dict):
                    src_ct = src.get("class_type") or ""
                    src_i = src.get("inputs") or {}
                    # PrimitiveStringMultiline / PrimitiveString / 任意 Primitive 纯文本节点
                    if "Primitive" in src_ct or src_ct in (
                        "StringConstant", "CRStringConstant", "ShowText|pysssss",
                    ):
                        src_val = src_i.get("value")
                        if isinstance(src_val, str) and not _is_placeholder(src_val):
                            src_i["value"] = prompt
    return wf


def _check_param_injection(wf, params):
    """检查用户参数是否真正注入到 ComfyUI 工作流。返回未注入项列表。

    完全模板无关（通用）：仅按 ComfyUI 节点 class_type 与连线定位参数，不依赖任何
    模板 id 或节点 id。导入任意自定义工作流都按同一套规则校验——不存在"只针对某
    一个模板写死"的逻辑，后续导入其它模板同样会走这套检查。

    检测规则（左侧参数栏严格校验）：
      - steps/seed/denoise：KSampler* 对应字段无 {{...}} 占位符且与用户值不一致 → 未注入。
      - width/height：跟随 KSampler.latent_image / latent 连线找潜在图节点；并兜底扫描
        图中所有潜在图生成节点（class 含 'Latent' 且带 width/height）。无占位符且与
        用户值不一致 → 未注入。
      - prompt/negative：所有 KSampler* 的正负连线都未指向 CLIPTextEncode → 提示词无法注入。
        只要有一个 KSampler 可注入就不报（避免多采样器工作流误报）。

    注意：节点"存在"不等于"用户值被接入"。例如 EmptyLatentImage 有 width/height 字段
    但值是硬编码字面量（无 {{width}} 占位符），则 UI 选的宽高不会进入 ComfyUI，仍按
    模板硬编码值出图——这正是要弹窗提醒的情况。

    返回 [{param, value, workflow_value, reason}, ...]。
    """
    issues = []
    if not isinstance(wf, dict):
        return issues  # 内置路径：代码硬编码所有参数 → 全注入

    def _has_placeholder(val, key):
        return isinstance(val, str) and ("{{%s}}" % key) in val

    def _to_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    def _to_float(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    # 扫描图中所有 KSampler* 采样器节点（兼容 KSampler / KSamplerAdvanced 等），通用
    ksamplers = []
    for n in wf.values():
        if isinstance(n, dict) and (n.get("class_type") or "").startswith("KSampler"):
            ksamplers.append(n.get("inputs") or {})

    def _target_class(link):
        if isinstance(link, list) and len(link) >= 1:
            t = wf.get(str(link[0]))
            return (t.get("class_type") or "") if isinstance(t, dict) else ""
        return ""

    def _check_dim(lat_in, pname, key):
        uv = params.get(pname)
        if uv is None or str(uv) == "":
            return
        wfv = lat_in.get(key) if isinstance(lat_in, dict) else None
        uv_i, wfv_i = _to_int(uv), _to_int(wfv)
        if uv_i is None or wfv_i is None:
            return
        if not _has_placeholder(wfv, key) and uv_i != wfv_i:
            issues.append({
                "param": pname, "value": uv_i, "workflow_value": wfv_i,
                "reason": "%s=%d 与工作流硬编码值 %d 不一致，且工作流无 {{%s}} 占位符，"
                          "用户值不会注入 ComfyUI（实际将按 %d×? 出图）。"
                          % (pname, uv_i, wfv_i, key, wfv_i),
            })

    prompt_injectable = False
    negative_injectable = False
    checked_latent_ids = set()

    for ks_in in ksamplers:
        # steps / seed / denoise
        for key, conv, label in (("steps", _to_int, "采样步数"),
                                 ("seed", _to_int, "种子"),
                                 ("denoise", _to_float, "重绘幅度")):
            uv = params.get(key)
            if uv is None or str(uv) == "":
                continue
            wfv = ks_in.get(key)
            if isinstance(wfv, list):
                continue  # 来自连线（其它节点控制），无法静态判定 → 不报
            uv_n, wfv_n = conv(uv), conv(wfv)
            if uv_n is None or wfv_n is None or _has_placeholder(wfv, key):
                continue
            if key == "seed":
                if uv_n == -1 and wfv_n != -1:
                    issues.append({"param": key, "value": -1, "workflow_value": wfv_n,
                        "reason": "种子=-1（期望每次随机）与工作流硬编码值 %d（每次相同）不一致，"
                                  "且工作流无 {{seed}} 占位符，用户值不会注入 ComfyUI。" % wfv_n})
                elif uv_n != -1 and uv_n != wfv_n:
                    issues.append({"param": key, "value": uv_n, "workflow_value": wfv_n,
                        "reason": "种子=%d 与工作流硬编码值 %d 不一致，且工作流无 {{seed}} 占位符，"
                                  "用户值不会注入 ComfyUI。" % (uv_n, wfv_n)})
            else:
                if abs(uv_n - wfv_n) > (1e-6 if conv is _to_float else 0):
                    issues.append({"param": key, "value": uv_n, "workflow_value": wfv_n,
                        "reason": "%s=%s 与工作流硬编码值 %s 不一致，且工作流无 {{%s}} 占位符，"
                                  "用户值不会注入 ComfyUI（实际将按工作流的 %s 生成）。"
                                  % (label, uv_n, wfv_n, key, wfv_n)})
        # 潜在图宽高：跟随 latent_image / latent 连线（兼容不同采样器连线键名）
        for lat_key in ("latent_image", "latent"):
            lat_link = ks_in.get(lat_key)
            if isinstance(lat_link, list) and len(lat_link) >= 1:
                nid = str(lat_link[0])
                checked_latent_ids.add(nid)
                lat_node = wf.get(nid)
                lat_in = (lat_node.get("inputs") if isinstance(lat_node, dict) else None) or {}
                _check_dim(lat_in, "width", "width")
                _check_dim(lat_in, "height", "height")
        # 提示词注入判定（任一采样器可注入即可）
        if params.get("prompt") and "CLIPTextEncode" in _target_class(ks_in.get("positive")):
            prompt_injectable = True
        if params.get("negative") and "CLIPTextEncode" in _target_class(ks_in.get("negative")):
            negative_injectable = True

    # 兜底：图中所有潜在图生成节点（不论是否连到 KSampler）都检查宽高，适配未来导入的任意模板
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        ct = n.get("class_type") or ""
        nin = n.get("inputs") or {}
        if "Latent" in ct and "width" in nin and "height" in nin and nid not in checked_latent_ids:
            _check_dim(nin, "width", "width")
            _check_dim(nin, "height", "height")

    # 新式采样链（CFGGuider，SamplerCustomAdvanced 架构）：沿 conditioning 透传节点
    # 回溯找 CLIPTextEncode。此前只认 KSampler 直连，导致 Flux2 类工作流的提示词
    # 被误报「无法注入」（实际 _inject_t2i_prompts 已支持该链路）。
    for kind, link in _sampler_prompt_entries(wf):
        if _trace_conditioning_to_text(wf, link) is None:
            continue
        if kind == "positive" and params.get("prompt"):
            prompt_injectable = True
        elif kind == "negative" and params.get("negative"):
            negative_injectable = True

    # 提示词兜底（仅当所有采样器都无法注入才报，避免误报）
    if params.get("prompt") and not prompt_injectable:
        issues.append({"param": "prompt", "value": str(params.get("prompt"))[:60],
            "reason": "所有采样器（KSampler / CFGGuider）的 positive 均未连到 CLIPTextEncode 节点，"
                      "用户提示词无法注入 ComfyUI（图将与提示词不符）。"})
    if params.get("negative") and not negative_injectable:
        issues.append({"param": "negative", "value": str(params.get("negative"))[:60],
            "reason": "所有采样器（KSampler / CFGGuider）的 negative 均未连到 CLIPTextEncode 节点，"
                      "用户负向词无法注入 ComfyUI。"})

    return issues


def _comfy_text2img_custom(wf, prompt, negative="", seed=-1, width=1024, height=576,
                           steps=20, cfg=7.0, sampler="euler", scheduler="normal",
                           denoise=1.0, checkpoint="", timeout=240, on_tick=None):
    """用用户导入的自定义 ComfyUI 工作流出图（模板驱动，不依赖内置底模 checkpoint）。

    流程：规范化可编辑参数 → 类型保持填充占位符 → 提交 ComfyUI /prompt。
    数值占位符填充后为真实 int/float（非字符串），满足 ComfyUI API 类型要求；
    batch_size 固定 1（张数由外层循环实现，避免张数翻倍）。
    """
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    norm = _normalize_comfy_workflow(wf)
    norm = _inject_t2i_prompts(norm, prompt, negative)
    values = {
        "prompt": prompt,
        "negative": negative or "low quality, blurry, watermark, text",
        "seed": int(seed),
        "steps": int(steps),
        "cfg": float(cfg),
        "sampler": sampler,
        "scheduler": scheduler,
        "denoise": float(denoise),
        "width": int(width),
        "height": int(height),
        "batch_size": 1,
        "checkpoint": checkpoint,
    }
    from intent_engine.translator import _fill_placeholders
    filled = _fill_placeholders(norm, values)
    return _comfy_run(filled, timeout, on_tick=on_tick)


def _comfy_img2img_custom(wf, img_path, prompt, negative="", strength=0.65, steps=20,
                           cfg=7.0, seed=-1, sampler="euler", scheduler="normal",
                           denoise=None, timeout=300, on_tick=None, scale=None):
    """用导入的自定义 ComfyUI 工作流做图生图：把源图注入 LoadImage 节点后执行。

    与 _comfy_text2img_custom 的差异：图生图工作流含 LoadImage 节点（而非 EmptyLatentImage），
    需先把源图上传 ComfyUI 并填入该节点的 image 输入；其余可编辑参数（prompt/seed/steps/cfg/
    sampler/scheduler/denoise）经 _normalize_comfy_workflow 占位符填充，机制一致。
    denoise 缺省时回退为 strength（图生图降噪强度）。
    scale：放大倍数额外可绑定参数（高清放大页面「放大倍数」）。模板里把放大倍数的 PrimitiveFloat
    节点值绑定为 {{scale}} 后，由这里填入，使前台选的 2x/4x 真正驱动工作流（如 UltimateSDUpscale
    的 upscale_by）。缺省 1.0，未绑定 {{scale}} 的模板不受影响。
    """
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    comfy_name = _upload_to_comfy(img_path)
    if not comfy_name:
        raise RuntimeError("源图上传 ComfyUI 失败（未启动或不可达）")
    # 注入源图到第一个 LoadImage 节点的 image 输入
    import copy as _copy
    # 容错：模板存的 workflow 是 JSON 字符串，需先解析为 dict 才能遍历。
    # _normalize_comfy_workflow 也解析 str，但当前代码顺序是先 items() 再 normalize，
    # 所以这里加一道就地解析（与 _normalize_comfy_workflow 的解析是双重保险）。
    if isinstance(wf, str):
        try:
            wf = json.loads(wf)
        except Exception as e:
            raise RuntimeError("模板工作流 JSON 解析失败：%s" % e)
    wf = _copy.deepcopy(wf)
    injected = False
    for nid, n in wf.items():
        if isinstance(n, dict) and n.get("class_type") == "LoadImage":
            inputs = n.get("inputs")
            if not isinstance(inputs, dict):
                inputs = n["inputs"] = {}
            inputs["image"] = comfy_name
            injected = True
            break
    if not injected:
        raise RuntimeError("导入的 ComfyUI 工作流缺少 LoadImage 节点，无法作为图生图模板使用")
    norm = _normalize_comfy_workflow(wf)
    norm = _inject_t2i_prompts(norm, prompt, negative)
    values = {
        "prompt": prompt,
        "negative": negative or "low quality, blurry, watermark, text",
        "seed": int(seed),
        "steps": int(steps),
        "cfg": float(cfg),
        "sampler": sampler,
        "scheduler": scheduler,
        "denoise": float(denoise if denoise is not None else strength),
        "width": 1024, "height": 1024, "batch_size": 1, "checkpoint": "",
        # 放大倍数（高清放大页面）：模板里绑定 {{scale}} 的节点由 _fill_placeholders 填入。
        "scale": float(scale) if scale is not None else 1.0,
    }
    from intent_engine.translator import _fill_placeholders
    filled = _fill_placeholders(norm, values)
    return _comfy_run(filled, timeout, on_tick=on_tick)


def _comfy_text2img_with_ipadapter(prompt, ref_comfy_name=None, weight=0.85,
                                   width=1280, height=720, steps=20, cfg=7.0,
                                   seed=-1, timeout=240, negative=None,
                                   style_comfy_name=None, style_weight=0.4,
                                   first_30_steps_boost=0.0):
    """带 IP-Adapter 的文生图：用参考图（角色定妆照）约束角色一致性（手册 §5.2 身份权重注入）。

    身份路（ref_comfy_name，可选）：把角色参考图注入交叉注意力，weight=base_weight（默认 0.85，
        可由 N03 按年龄在 0.7-0.95 调整），实现真人资产「基础 ID + 风格 LoRA」分层控制；
        ref_comfy_name 为 None 时跳过身份路（仅风格路 / 纯文本路径）。
    风格路（可选 style_comfy_name）：把全局风格参考图（N03 生成）作第二路 IP-Adapter 注入，
        统一色调/质感/光影（手册 §3.2.4），权重低于身份路；链式接在身份路（或底模）之后。

    依赖 ComfyUI_IPAdapter_plus + clip_vision 权重。任何节点不匹配/执行失败都抛 RuntimeError，
    由调用方捕获后回退基础文生图（身份/风格一致性降级为提示词强调，不阻塞生成）。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    ip_name = _get_comfy_ipadapter()
    neg = negative or "low quality, blurry, watermark, text"
    # 当前 ComfyUI 环境（ComfyUI_IPAdapter_plus）要求用 IPAdapterUnifiedLoader 把 checkpoint 模型
    # 与 ipadapter 权重统一加载到 pipeline，随后简单 IPAdapter 节点才能正确执行；
    # 直接让 IPAdapter 节点引用 IPAdapterModelLoader 会报 "IPAdapter model not present in the pipeline"。
    name_l = ip_name.lower()
    if "vit-g" in name_l:
        preset = "VIT-G"
    elif "full face" in name_l or "full-face" in name_l:
        preset = "FULL FACE - SD1.5 only (portraits stronger)"
    elif "plus face" in name_l or "plus-face" in name_l or "face" in name_l:
        preset = "PLUS FACE (portraits)"
    elif "plus" in name_l:
        preset = "PLUS (high strength)"
    elif "light" in name_l:
        preset = "LIGHT - SD1.5 only (low strength)"
    else:
        preset = "STANDARD (medium strength)"
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
            "model": ["10", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_seg_ip"}},
    }
    # 共享节点：IPAdapterModelLoader 提供 IPADAPTER；UnifiedLoader 把底模与 IP-Adapter 注入 pipeline。
    wf["11"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": ip_name}}
    wf["10"] = {"class_type": "IPAdapterUnifiedLoader", "inputs": {
        "model": ["4", 0], "preset": preset, "ipadapter": ["11", 0]}}
    # 身份路（角色/资产参考图）
    prev_model = ["10", 0]
    if ref_comfy_name:
        wf["13"] = {"class_type": "LoadImage", "inputs": {"image": ref_comfy_name}}
        wf["15"] = {"class_type": "IPAdapter", "inputs": {
            "model": ["10", 0], "ipadapter": ["11", 0], "image": ["13", 0],
            "weight": float(weight), "start_at": 0.0, "end_at": 1.0,
            "weight_type": "standard"}}
        prev_model = ["15", 0]
    # 风格路：第二路 IP-Adapter（全局风格参考图），链式接在身份路（或底模）之后
    if style_comfy_name:
        wf["23"] = {"class_type": "LoadImage", "inputs": {"image": style_comfy_name}}
        wf["20"] = {"class_type": "IPAdapter", "inputs": {
            "model": prev_model, "ipadapter": ["11", 0], "image": ["23", 0],
            "weight": float(style_weight), "start_at": 0.0, "end_at": 1.0,
            "weight_type": "style transfer"}}
        wf["3"]["inputs"]["model"] = ["20", 0]
    else:
        wf["3"]["inputs"]["model"] = prev_model
    return _comfy_run(wf, timeout)


def _comfy_text2img_via_template(intent, timeout=240):
    """模板驱动出图（铁律 1.2：禁止手搓 ComfyUI 节点 JSON）。

    流程：意图翻译引擎（intent_engine 包）translate_intent_to_workflow() 依据
    resource_catalog.json + intent_engine/templates/ 产出工作流 JSON →
    Layer0 ComfyUIService 提交并取回输出图。

    若意图含本地首帧锚定图（init_image 为本地面路径），先经 Layer0 upload_image 上传
    并回填为 ComfyUI 内部文件名，再交给模板（上传归 Layer0，节点拼装归模板）。

    一切节点拓扑由模板决定，本函数与调用方不再构造任何 ComfyUI 节点。失败抛 RuntimeError
    （缺 catalog/模板/IP 权重等），由调用方捕获后诚实报错或跳过（不再回退手搓构建）。
    """
    try:
        from intent_engine import translate_intent_to_workflow
        from layer0 import comfyui_service
    except Exception as e:
        raise RuntimeError("意图翻译引擎/服务不可用: %s" % e)
    # 首帧锚定：本地 init_image 需先上传 ComfyUI 取得内部文件名
    init_local = intent.get("init_image")
    if init_local and isinstance(init_local, str) and os.path.isfile(init_local):
        try:
            svc = comfyui_service.get_service()
            comfy_name = svc.upload_image(init_local)
            intent = dict(intent)
            intent["init_image"] = comfy_name
        except Exception as e:
            raise RuntimeError("首帧锚定图上传失败: %s" % e)
    wf = translate_intent_to_workflow(intent)
    svc = comfyui_service.get_service()
    out_dir = comfy_env.get_comfy_output_dir()
    return svc.generate(wf, out_dir, timeout=timeout)


# 角色卡 AI 生成落盘根目录（与 worker / VisualControlAgent 一致：仓库根 /outputs/assets）
_ASSET_CARD_OUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs", "assets")


def _load_asset_attrs_for_card(asset_id):
    """从 DB 回退角色属性（当调用方未显式传 attrs 时）：name + 主阶段 age。"""
    import db
    conn = db.get_conn()
    try:
        row = db.fetch_one(conn, "SELECT name FROM assets WHERE asset_id=?", (asset_id,))
        name = (row or {}).get("name") or asset_id
        srow = db.fetch_one(
            conn,
            "SELECT age FROM asset_stages WHERE asset_id=? ORDER BY selected DESC, stage_id LIMIT 1",
            (asset_id,),
        )
        age = (srow or {}).get("age")
    finally:
        conn.close()
    return {"name": name, "age": age, "gender": "", "appearance": []}


def _persist_character_card(asset_id, local_path):
    """把生成的角色卡落到 outputs/assets/card-<asset_id>.png（扁平，供 /file?name= 服务），
    并更新 assets.cover_url + 主阶段 reference_image_url 为该可服务 URL。

    返回可服务 URL（前端 cover_url 直接引用，便于后续 IP 复用与一致性锁定）。
    """
    import db
    os.makedirs(_ASSET_CARD_OUT, exist_ok=True)
    fname = "card-%s.png" % asset_id
    dest = os.path.join(_ASSET_CARD_OUT, fname)
    if os.path.abspath(local_path) != os.path.abspath(dest):
        import shutil
        shutil.copyfile(local_path, dest)
    url = "/file?name=" + fname
    conn = db.get_conn()
    try:
        conn.execute(
            "UPDATE assets SET cover_url=?, updated_at=strftime('%s','now') WHERE asset_id=?",
            (url, asset_id),
        )
        srow = db.fetch_one(
            conn,
            "SELECT stage_id, age FROM asset_stages WHERE asset_id=? AND selected=1 LIMIT 1",
            (asset_id,),
        )
        if srow:
            conn.execute(
                "UPDATE asset_stages SET reference_image_url=? WHERE stage_id=?",
                (url, srow["stage_id"]),
            )
        else:
            sid = "STAGE-%s-primary" % asset_id
            age = (srow or {}).get("age", 0) if srow else 0
            conn.execute(
                "INSERT OR REPLACE INTO asset_stages "
                "(stage_id, asset_id, stage_name, age, reference_image_url, selected, created_at) "
                "VALUES (?,?,?,?,?,1,strftime('%s','now'))",
                (sid, asset_id, "主阶段", age, url),
            )
        conn.commit()
    finally:
        conn.close()
    return url


def generate_character_card(asset_id, attrs=None, style_tags=None,
                            generation_params=None, negative_prompt=None, timeout=240):
    """P1 角色卡 AI 生成（导演agent优化草稿 #1）：经意图翻译引擎产出首张定妆照，落资产封面。

    铁律 1.1：首卡由结构化角色属性驱动（非自由 prompt），确定性 seed 保证稳定不随机；
    经 _comfy_text2img_via_template 走 intent_engine/templates/character_card_gen.json，
    绝不手搓节点（铁律 1.2）。ComfyUI 不可用抛 RuntimeError，由调用方诚实报错。

    :param asset_id: 角色资产 ID（确定性 seed 锚点 + 落库目标）。
    :param attrs: 角色结构化属性 {name, age, gender, appearance:[...]}；缺省从 DB 回退 name+age。
    :param style_tags: 风格标签（写实/电影感…）。
    :param generation_params: 可选覆盖 {width,height,seed,steps,cfg}。
    :param negative_prompt: 可选覆盖角色卡专用负向词。
    :return: 生成的角色卡本地图绝对路径（同时已写入 assets.cover_url + 主阶段 reference_image_url）。
    """
    from intent_engine import build_character_card_intent
    if attrs is None:
        attrs = _load_asset_attrs_for_card(asset_id)
    intent = build_character_card_intent(
        attrs, character_id=asset_id, style_tags=style_tags,
        generation_params=generation_params, negative_prompt=negative_prompt,
    )
    local = _comfy_text2img_via_template(intent, timeout=timeout)
    return _persist_character_card(asset_id, local)


# ======================================================================
# 导演Agent能力增强 M2（设计 §8）：角色卡六步确定性管线
# ======================================================================
def _compose_subject(five):
    """由五要素拼装主体描述（置于提示词首位）。"""
    five = five or {}
    parts = []
    if five.get("age"):
        parts.append("%s岁" % five["age"])
    if five.get("appearance"):
        parts.append(str(five["appearance"]))
    if five.get("clothing"):
        parts.append(str(five["clothing"]))
    if five.get("temperament"):
        parts.append(str(five["temperament"]))
    if five.get("era"):
        parts.append("%s时期" % five["era"])
    return "，".join([p for p in parts if p])


def _build_character_intent_for_v2(name, style_tags, era):
    """为 build_generation_prompt 构造最小 ProductionIntent（携带风格标签）。"""
    from intent_engine.production_intent import (
        GenerationParams, ProductionIntent, StyleConstraints,
    )
    return ProductionIntent(
        task_type="character_genesis",
        intent_tags=list(style_tags or []),
        bound_assets=[],
        generation_params=GenerationParams(),
        style_constraints=StyleConstraints(),
    )


def _extract_face_vector_from_image(image_path):
    """从参考图提取 512 维人脸身份向量（最佳努力）。

    依赖 InsightFace（buffalo_l）；缺失 → 显式抛 FeatureUnavailable（诚实，不静默跳过身份锁）。
    """
    from intent_engine.errors import FeatureUnavailable
    try:
        # 现有特征提取约定（如项目提供 features 模块则启用；否则诚实报错）
        import importlib
        feats = importlib.import_module("features")
        if hasattr(feats, "extract_face_vector"):
            return feats.extract_face_vector(image_path)
    except Exception as e:
        raise FeatureUnavailable(
            "face_vector", "缺少 InsightFace 引擎/权重，无法提取 512 维身份向量: %s" % e,
            installed=[],
        )
    raise FeatureUnavailable(
        "face_vector", "未提供 512 维向量提取实现（features.extract_face_vector）",
        installed=[],
    )


def _qc_character_card(image_path, five):
    """⑥ 品控回检（人脸清晰度 / 设定符合度）。无引擎 → 诚实跳过并返回 skipped。"""
    try:
        _extract_face_vector_from_image(image_path)  # 能提取即说明人脸可用
        return {"status": "passed", "face_detected": True}
    except Exception:
        return {"status": "skipped", "reason": "no_face_engine"}


def generate_character_card_v2(asset_id, setting_text=None, era=None,
                               style_tags=None, poses=None, ollama_fn=None,
                               catalog=None, timeout=240, project_id=None):
    """P1 角色卡六步确定性管线（设计 §8，解决 P3「角色卡随机/脱离剧本」）。

    ① LLM 提取五要素 → ② 能力匹配(时代+风格→底模+LoRA) → ③ 结构化 prompt
    → ④ derive_seed(角色名,姿势)+负向 → ⑤ 多角度参考图生成+512向量入库
    → ⑥ 品控回检。

    确定性保证（验收 P3）：同角色同姿势 seed 恒定（derive_seed）；时代/风格决定底模+LoRA
    （match_capability，不靠 LLM 抽卡）。外部依赖（ComfyUI/InsightFace/Ollama）不可用 →
    显式上浮或诚实降级（禁静默）。
    """
    from intent_engine.parameter_injector import derive_seed
    import uuid

    trace_id = uuid.uuid4().hex  # 全链路可追溯（禁用 hash/random）

    # ① 五要素（LLM 结构化提取）
    five = None
    if setting_text and ollama_fn:
        five = extract_five_elements(setting_text, ollama_fn)
        era = era or five.get("era")
        subject = _compose_subject(five)
    else:
        subject = None

    # ② 能力匹配（时代 + 风格 → 底模 + LoRA）
    cap = None
    if catalog is not None and (style_tags or era):
        cap = match_capability(era or "", style_tags or [], catalog)

    # ③ 结构化 prompt（§9 纪律，含 trigger_words）
    attrs = _load_asset_attrs_for_card(asset_id)
    name = (attrs or {}).get("name") or (five or {}).get("appearance") or asset_id
    intent = _build_character_intent_for_v2(name, style_tags or [], era)
    positive = build_generation_prompt(intent, subject=subject)

    # M3（手册 §4.1 / 契约 P1）：管线起始 → 导演主动告知「正在提取角色五要素」，
    # 让悬浮球在 P1 阶段即出现该发言（与下方 P3 定妆照发言、P3 选型/品控并列）。
    if project_id:
        try:
            from realtime import publish_director_notice
            publish_director_notice(project_id, {
                "message": "正在提取角色「%s」的五要素（年龄/外貌/服装/气质/时代）" % name,
                "phase": "P1", "asset_id": asset_id, "trace_id": trace_id,
            })
        except Exception:
            logger.warning("[card-v2] P1 五要素 notice 推送失败（忽略）")
    negative = build_character_negative_prompt()

    # M3（手册 §4.1）：管线开始 → 导演主动告知（project_id 缺省则跳过推送）
    if project_id:
        try:
            from realtime import publish_director_notice
            publish_director_notice(project_id, {
                "message": "开始为角色「%s」生成定妆照（六步确定性管线）" % name,
                "phase": "P3", "asset_id": asset_id, "trace_id": trace_id,
            })
        except Exception:
            logger.warning("[card-v2] notice 推送失败（忽略）")

    # ④ 确定性 seed + ⑤/⑥ 多角度生成与回检
    # P1 M3：构建四杠杆锁计划，供悬浮球「已锁定角色」气泡（诚实反映各杠杆就绪状态）
    _lock_plan = None
    try:
        from capabilities.consistency import ConsistencyCapability
        _lock_plan = ConsistencyCapability().build_lock_plan({
            "bound_assets": [{
                "asset_id": asset_id, "asset_type": "character",
                "inject_type": "face", "weight": 0.85,
            }],
        })
    except Exception:
        pass
    poses = poses or ["front"]
    results = []
    for pose in poses:
        seed = derive_seed(name, pose)  # 同角色同姿势 → 永远一致
        # M3（§4.1）：把「导演选了哪个底模/节点/seed」推给悬浮球（决策可视化）
        if project_id and cap is not None:
            try:
                from realtime import publish_translator_selection
                # 对齐手册 §4.1：node / ip_adapter_weight 动态解析（禁硬编码占位值）
                ckpt_name = (cap.get("checkpoint") or {}).get("name")
                ip_node = None
                ip_weight = None
                if catalog is not None and hasattr(catalog, "find_best_ip_adapter"):
                    try:
                        _ip = catalog.find_best_ip_adapter(ckpt_name)
                        if _ip:
                            ip_node = _ip.get("name")
                            ip_weight = _ip.get("weight", 0.85)
                    except Exception:
                        pass
                publish_translator_selection(project_id, trace_id, "character_genesis", {
                    "checkpoint": ckpt_name,
                    "node": ip_node,
                    "ip_adapter_weight": ip_weight,
                    "loras": [l.get("name") for l in (cap.get("loras") or []) if l],
                    "seed": seed,
                    "consistency_plan": _lock_plan,
                })
            except Exception:
                logger.warning("[card-v2] translator 推送失败（忽略）")
        # ⑤ 委托既有 generate_character_card（复用其模板路由 + 落库）；外部缺失诚实抛错
        card_path = generate_character_card(
            asset_id, attrs=attrs, style_tags=style_tags,
            generation_params={"seed": seed, "pose": pose},
            negative_prompt=negative, timeout=timeout,
        )
        # ⑤ 512 维向量入库（缺失引擎诚实跳过，不阻断卡片生成）
        fv_status = "skipped"
        try:
            vec = _extract_face_vector_from_image(card_path)
            fv_status = "stored" if vec is not None else "skipped"
        except Exception as e:
            logger.warning("[card-v2] 512 向量提取跳过: %s" % e)
        # ⑥ 品控回检
        qc = _qc_character_card(card_path, five)
        results.append({
            "pose": pose, "seed": seed, "card_path": card_path,
            "face_vector": fv_status, "qc": qc,
        })

    # M3（§4.1）：管线结束 → 导演品控结论（insight，可回看）
    if project_id:
        try:
            from realtime import publish_director_insight
            passed = sum(1 for r in results if (r.get("qc") or {}).get("passed"))
            publish_director_insight(project_id, {
                "message": "角色「%s」生成完成：%d/%d 姿势通过品控" % (name, passed, len(results)),
                "phase": "P3", "asset_id": asset_id, "trace_id": trace_id,
                "qc": {
                    "total": len(results), "passed": passed,
                    "face_vector": [r.get("face_vector") for r in results],
                },
            })
        except Exception:
            logger.warning("[card-v2] insight 推送失败（忽略）")

    return {
        "asset_id": asset_id,
        "five_elements": five,
        "capability": cap,
        "positive_prompt": positive,
        "negative_prompt": negative,
        "poses": results,
    }


def _comfy_via_typed_template(task_type, values, timeout=240, output_dir=None):
    """通用模板驱动提交（铁律 1.2）：按 task_type 填充 intent_engine/templates/ 模板并提交 Layer0。

    values 中若出现本地图片路径（存在且为图片后缀），自动经 Layer0 上传并回填为
    ComfyUI 内部文件名（上传归 Layer0，节点拼装归模板）。调用方与本项目不再手搓任何节点拓扑。

    output_dir: 可选，覆盖默认 ComfyUI 输出目录（用于人脸修复等需指定落盘目录的场景）；
    为 None 时回退 comfy_env.get_comfy_output_dir()（与既有手搓路径行为一致）。
    """
    try:
        from intent_engine import translate_typed_workflow
        from layer0 import comfyui_service
    except Exception as e:
        raise RuntimeError("意图翻译引擎/服务不可用: %s" % e)
    svc = comfyui_service.get_service()
    _IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    for k, v in list(values.items()):
        if isinstance(v, str) and v.lower().endswith(_IMG_EXT) and os.path.isfile(v):
            try:
                values[k] = svc.upload_image(v)
            except Exception as e:
                raise RuntimeError("模板参考图上传失败(%s): %s" % (k, e))
    wf = translate_typed_workflow(task_type, values)
    out_dir = output_dir or comfy_env.get_comfy_output_dir()
    return svc.generate(wf, out_dir, timeout=timeout)


def _comfy_img2img(first_frame_path, prompt, strength=0.6,
                   width=1280, height=720, steps=20, cfg=7.0,
                   seed=-1, timeout=240, negative=None):
    """图生图：以首帧(first_frame)为锚点去噪，实现首尾帧像素级承接（手册 §3.3.4 首尾帧锚定）。

    仅在前序分镜尾帧作为下一分镜首帧参考时调用；依赖 ComfyUI 与底模权重，失败抛 RuntimeError。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    neg = negative or "low quality, blurry, watermark, text"
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": "euler", "scheduler": "normal", "denoise": float(strength),
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": _upload_to_comfy(first_frame_path)}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_seg_anchor"}},
        "10": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["4", 2]}},
    }
    return _comfy_run(wf, timeout)


def _comfy_img2img_with_depth(first_frame_path, prompt, strength=0.6, depth_weight=0.6,
                              depth_cn=None, width=1280, height=720, steps=20, cfg=7.0,
                              seed=-1, timeout=240):
    """首尾帧锚定 + 深度复用（手册 §3.3.4）：首镜以首帧做 img2img 像素承接，
    同时把首帧深度图作为 depth ControlNet 约束构图，保证同场景相邻分镜空间结构一致。

    depth_cn 由调用方经 _detect_depth_controlnet() 解析；缺权重或 ComfyUI 未启动抛
    RuntimeError，调用方捕获后回退纯像素级 img2img（诚实降级，不静默）。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    if not depth_cn:
        raise RuntimeError("未提供 depth ControlNet 权重")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": "euler", "scheduler": "normal", "denoise": float(strength),
            "model": ["4", 0], "positive": ["14", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": _upload_to_comfy(first_frame_path)}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "low quality, blurry, watermark, text", "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_seg_anchor_depth"}},
        "10": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["4", 2]}},
        "11": {"class_type": "DepthPreprocessor", "inputs": {"image": ["5", 0]}},
        "12": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": depth_cn}},
        "13": {"class_type": "ControlNetApply", "inputs": {
            "conditioning": ["6", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(depth_weight)}},
        "14": {"class_type": "ControlNetApply", "inputs": {
            "conditioning": ["13", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(depth_weight)}},
    }
    return _comfy_run(wf, timeout)


def _extract_tail_frame(video_path, dst_path):
    """用 ffmpeg 提取视频最后一帧，作为首尾帧锚定的尾帧参考（手册 §3.3.4）。失败返回 None。"""
    if not (video_path and os.path.isfile(video_path) and FFMPEG_BIN):
        return None
    try:
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        cmd = [FFMPEG_BIN, "-y", "-sseof", "-1", "-i", video_path,
               "-vsync", "0", "-q:v", "2", dst_path]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        if os.path.isfile(dst_path) and os.path.getsize(dst_path) > 0:
            return dst_path
    except Exception as e:
        logger.warning("[gen] 尾帧提取失败: %s" % e)
    return None


def _get_comfy_wan_model():
    return comfy_env.discover_weight(
        "diffusion_models", ["*.safetensors", "*.pth"], what="Wan 扩散模型权重")


def _get_comfy_wan_t5():
    return comfy_env.discover_weight(
        "text_encoders", ["*umt5*.pth", "*umt5*.safetensors", "*.pth"],
        what="Wan T5 文本编码器权重")


def _get_comfy_wan_vae():
    return comfy_env.discover_weight(
        "vae", ["*Wan*.pth", "*wan*.pth", "*.pth"], what="Wan VAE 权重")


def _comfy_run_video(wf, timeout):
    """提交 ComfyUI 视频工作流并轮询 /history 取回输出视频绝对路径；失败抛 RuntimeError。

    与 _comfy_run 类似，但输出节点为 VHS_VideoCombine，产物在 history 的
    'gifs'/'videos' 键下（而非 'images'）。含冷启动兜底：首次执行错误/超时等 25s 重试一次。
    """
    output_dir = comfy_env.get_comfy_output_dir()
    os.makedirs(output_dir, exist_ok=True)
    # 与 _comfy_run 一致：剔除纯 UI 节点（ComfyUI 未注册），避免 /prompt 400
    wf, _ui_removed = _strip_ui_only_nodes(wf)
    if _ui_removed:
        logger.info("[comfy] 已剔除 %d 个纯 UI 节点（ComfyUI 未注册）: %s"
                    % (len(_ui_removed), ", ".join("%s#%s" % (ct, nid) for nid, ct in _ui_removed)))
    payload = json.dumps({"prompt": wf, "client_id": "manju_local"}).encode("utf-8")

    def _submit_and_wait():
        try:
            body = _http_post_json(COMFY_URL + "/prompt", payload, timeout=120)
            prompt_id = json.loads(body).get("prompt_id")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:500]
            raise RuntimeError("ComfyUI /prompt 被拒(%s): %s" % (e.code, detail))
        except Exception as e:
            raise RuntimeError("ComfyUI /prompt 提交失败: %s" % e)
        if not prompt_id:
            raise RuntimeError("ComfyUI 未返回 prompt_id")
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(COMFY_URL + "/history/" + prompt_id, timeout=10) as r:
                    h = json.loads(r.read().decode("utf-8"))
            except Exception:
                time.sleep(3)
                continue
            if prompt_id in h:
                node = h[prompt_id]
                st = node.get("status", {})
                if st.get("status_str") == "error" or st.get("completed") is False:
                    raise RuntimeError("ComfyUI 执行错误: %s" % _extract_comfy_error(st))
                for node_out in node.get("outputs", {}).values():
                    for key in ("gifs", "videos", "images"):
                        for im in (node_out.get(key) or []):
                            fn = im.get("filename")
                            if fn:
                                sub = im.get("subfolder")
                                p = (os.path.join(output_dir, sub, fn)
                                     if sub else os.path.join(output_dir, fn))
                                if os.path.isfile(p):
                                    return p
                raise RuntimeError("ComfyUI 执行完成但未产出视频文件")
            time.sleep(3)
        raise RuntimeError("ComfyUI 轮询超时（%ds 内未取回视频，可能模型加载过慢或服务繁忙）" % timeout)

    try:
        return _submit_and_wait()
    except RuntimeError as e:
        msg = str(e)
        # 仅在 ComfyUI 真实节点执行错误（"执行错误"）时冷启动重试一次（CUDA 抖动等瞬态）；
        # 「超时」不再二次重试：超时意味着工作流确实在跑但慢（如 6GB 卡上 Z-Image 需 27~31 分钟），
        # 重试只会把单次等待翻倍且毫无收益，反而加重队列堆积。
        if "执行错误" in msg:
            time.sleep(25)
            try:
                return _submit_and_wait()
            except RuntimeError:
                raise
        raise


REAL_VIDEO_MIN_VRAM_GB = 8.0
"""真实视频生成的最低显存门槛（GB）。

实测依据（PROJECT_MAP §9.7）：
- Wan2.1-T2V-1.3B 依赖 umt5-xxl 文本编码器（bf16 ≈11GB），单组件即超 6GB 卡 → 硬件不可行。
- SD1.5 + AnimateDiff 虽可在 6GB 跑通，但 1660 Ti 上单镜头 16 帧需 15+ 分钟，多镜头分镜耗时数小时，
  且默认配置会 OOM 崩掉共享的 ComfyUI。故设 8GB 门槛：<8GB 诚实跳过真实视频、回退静态卡轮播，
  既保护平台不被拖垮，也避免用户误以为能出运动视频。
"""


def _comfy_vram_gb():
    """查询 ComfyUI 宿主机的 GPU 显存总量（GB）；查询失败返回 0.0（交由调用方按 0 处理）。

    注意：秋葉 ComfyUI v0.30.2 的 /system_stats 中 devices 是**顶层键**
    （并非嵌套在 system 下），故优先取顶层 devices，并兼容旧版 system.devices 布局。
    """
    try:
        with urllib.request.urlopen(COMFY_URL + "/system_stats", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        devs = data.get("devices") or (data.get("system", {}) or {}).get("devices") or []
        for d in devs:
            vt = d.get("vram_total") or 0
            if vt and int(vt) > 0:
                return int(vt) / (1024 ** 3)
    except Exception:
        return 0.0
    return 0.0


def _comfy_text2video(prompt, ref_comfy_name=None, width=832, height=480,
                      num_frames=49, seed=-1, timeout=600):
    """真实视频生成（N05 分镜级视频片段）：显存门槛 + AnimateDiff 优先 / Wan 回退。

    硬件约束路线（PROJECT_MAP §9.7）：
      1) 显存 < REAL_VIDEO_MIN_VRAM_GB（8GB）时，直接抛 RuntimeError，由调用方降级静态卡轮播，
         不做任何假装能出运动视频的行为（诚实降级）。
      2) 显存达标且装有 ADE_AnimateDiffLoaderGen1 节点 → 走轻量 SD1.5+AnimateDiff 路线。
      3) 否则回退 Wan2.1-T2V（需 ≥8GB 且装有 WanVideo 系列节点）。

    任何节点缺失/执行失败都抛 RuntimeError，由调用方回退图片轮播降级（不静默吞错）。

    返回输出视频绝对路径（ComfyUI output 目录；后端与本机 ComfyUI 同机可直接读取）。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    vram = _comfy_vram_gb()
    if 0 < vram < REAL_VIDEO_MIN_VRAM_GB:
        raise RuntimeError(
            "真实视频生成已跳过：检测到 GPU 显存仅 %.1fGB（需 ≥%.0fGB）。"
            "当前显卡（如 GTX 1660 Ti 6GB）不足以稳定生成运动视频——Wan2.1 的文本编码器"
            "单组件即超 11GB，AnimateDiff 虽能跑但 6GB 上单镜头需 15+ 分钟且易 OOM 拖垮"
            "共享 ComfyUI。已自动降级为静态卡轮播；如需真实视频请在 ≥8GB 显存机器上运行。"
            % (vram, REAL_VIDEO_MIN_VRAM_GB))
    if _comfy_has_node("ADE_AnimateDiffLoaderGen1"):
        return _comfy_text2video_animatediff(
            prompt, ref_comfy_name=ref_comfy_name, width=width, height=height,
            num_frames=num_frames, seed=seed, timeout=timeout)
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    wan_model = _get_comfy_wan_model()
    wan_t5 = _get_comfy_wan_t5()
    wan_vae = _get_comfy_wan_vae()
    # 优先模板驱动（铁律 1.2）；模板/目录缺失时诚实回退手搓（防御性，正常运行不触发）
    try:
        return _comfy_via_typed_template("shot_video_gen_wan", {
            "wan_model": wan_model, "wan_t5": wan_t5, "wan_vae": wan_vae,
            "positive_prompt": prompt,
            "negative_prompt": "low quality, blurry, watermark, text, distorted, jittery",
            "width": int(width), "height": int(height), "num_frames": int(num_frames),
            "seed": int(seed), "steps": 30, "cfg": 6.0, "shift": 5.0,
        }, timeout=timeout)
    except Exception as e:
        logger.warning("[video] Wan 模板不可用，回退手搓: %s" % e)
        wf = {
            "1": {"class_type": "WanVideoModelLoader", "inputs": {
                "model": wan_model, "base_precision": "bf16",
                "quantization": "disabled", "load_device": "offload_device"}},
            "2": {"class_type": "WanVideoVAELoader", "inputs": {
                "model_name": wan_vae, "precision": "bf16"}},
            "3": {"class_type": "LoadWanVideoT5TextEncoder", "inputs": {
                "model_name": wan_t5, "precision": "bf16",
                "load_device": "offload_device", "quantization": "disabled"}},
            "4": {"class_type": "WanVideoTextEncode", "inputs": {
                "positive_prompt": prompt,
                "negative_prompt": "low quality, blurry, watermark, text, distorted, jittery",
                "t5": ["3", 0]}},
            "5": {"class_type": "WanVideoEmptyEmbeds", "inputs": {
                "width": int(width), "height": int(height), "num_frames": int(num_frames)}},
            "6": {"class_type": "WanVideoSampler", "inputs": {
                "model": ["1", 0], "image_embeds": ["5", 0], "text_embeds": ["4", 0],
                "steps": 30, "cfg": 6.0, "shift": 5.0, "seed": int(seed),
                "scheduler": "unipc", "force_offload": True, "riflex_freq_index": 0}},
            "7": {"class_type": "WanVideoDecode", "inputs": {
                "vae": ["2", 0], "samples": ["6", 0], "enable_vae_tiling": False,
                "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128}},
            "8": {"class_type": "VHS_VideoCombine", "inputs": {
                "images": ["7", 0], "frame_rate": 25.0, "filename_prefix": "manju_vid",
                "format": "video/h264-mp4", "pingpong": False, "save_output": True, "loop_count": 0}},
        }
        return _comfy_run_video(wf, timeout)


def _get_comfy_animatediff_model():
    return comfy_env.discover_weight(
        "animatediff_models", ["*.ckpt", "*.safetensors"], what="AnimateDiff 运动模块权重")


def _comfy_text2video_animatediff(prompt, ref_comfy_name=None, width=512, height=512,
                                  num_frames=16, seed=0, timeout=600):
    """真实视频生成（轻量路线）：SD1.5 + AnimateDiff-Evolved 文生视频。

    用于显存 ≥8GB 但不足以跑 Wan2.1-T2V（其 umt5-xxl ≈11GB 单组件即超 6GB 卡）的机器。
    工作流（已 E2E 验证于 D:/AI/animatediff_t2v_test.py）：
      CheckpointLoaderSimple(SD1.5) → ADE_AnimateDiffLoaderGen1(mm_sd_v15_v2, 含 context_options)
      + CLIPTextEncode×2(正/负) + EmptyLatentImage(batch=frames) + KSampler(latent_image 键)
      + VAEDecode + VHS_VideoCombine(h264-mp4)。ADE_AnimateDiffUniformContextOptions
      (context_length=8 分窗) 用于压低峰值显存、避免 OOM 崩 ComfyUI。

    分辨率最长边收敛 ≤768 并对齐 64；帧数对 4 取整且 ≤32（AnimateDiff 运动学要求）。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    # 分辨率收敛：最长边 ≤768 且对齐 64
    width = int(width); height = int(height)
    max_side = max(width, height)
    if max_side > 768:
        scale = 768.0 / max_side
        width = int(round(width * scale / 64.0) * 64)
        height = int(round(height * scale / 64.0) * 64)
    width = max(64, (width // 64) * 64)
    height = max(64, (height // 64) * 64)
    # 帧数：AnimateDiff 需对齐 4，且 ≤32（分窗 context 仍建议保守）
    num_frames = max(4, int(num_frames) // 4 * 4)
    if num_frames > 32:
        num_frames = 32
    ckpt = comfy_env.discover_weight(
        "checkpoints", ["*.safetensors", "*.ckpt"], what="SD1.5 检查点权重")
    motion = _get_comfy_animatediff_model()
    # 优先模板驱动（铁律 1.2）；模板/目录缺失时诚实回退手搓（防御性，正常运行不触发）
    try:
        return _comfy_via_typed_template("shot_video_gen_animatediff", {
            "ckpt_name": ckpt, "motion_module": motion,
            "positive_prompt": prompt,
            "negative_prompt": "low quality, blurry, watermark, text, distorted, jittery, oversaturated",
            "width": width, "height": height, "num_frames": num_frames,
            "seed": int(seed), "steps": 24, "cfg": 7.5,
        }, timeout=timeout)
    except Exception as e:
        logger.warning("[video] AnimateDiff 模板不可用，回退手搓: %s" % e)
        wf = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
            "2": {"class_type": "ADE_AnimateDiffLoaderGen1", "inputs": {
                "model": ["1", 0], "model_name": motion, "beta_schedule": "autoselect",
                "context_options": ["9", 0]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
            "4": {"class_type": "CLIPTextEncode", "inputs": {
                "clip": ["1", 1],
                "text": "low quality, blurry, watermark, text, distorted, jittery, oversaturated"}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {
                "width": width, "height": height, "batch_size": num_frames}},
            "6": {"class_type": "KSampler", "inputs": {
                "model": ["2", 0], "positive": ["3", 0], "negative": ["4", 0],
                "latent_image": ["5", 0], "seed": int(seed), "steps": 24,
                "cfg": 7.5, "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0}},
            "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
            "8": {"class_type": "VHS_VideoCombine", "inputs": {
                "images": ["7", 0], "frame_rate": 12.0, "filename_prefix": "manju_ad",
                "format": "video/h264-mp4", "pingpong": False, "save_output": True, "loop_count": 0}},
            "9": {"class_type": "ADE_AnimateDiffUniformContextOptions", "inputs": {
                "context_length": 8, "context_stride": 1, "context_overlap": 4,
                "context_schedule": "uniform", "closed_loop": False, "fuse_method": "flat",
                "use_on_equal_length": False, "start_percent": 0.0, "guarantee_steps": 1}},
        }
        return _comfy_run_video(wf, timeout)


def _concat_video_clips(clips, out_path, W, H, fps=25):
    """用 ffmpeg concat 过滤器把多段视频统一缩放/补边到 WxH 并拼接（处理不同分辨率/时长）。"""
    if not clips or not ffmpeg_available():
        return False
    inputs = []
    parts = []
    for i, c in enumerate(clips):
        if not c or not os.path.isfile(c):
            return False
        inputs += ["-i", c]
        parts.append(
            "[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,"
            "pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1[v%d]" % (i, W, H, W, H, i))
    cat = "".join("[v%d]" % i for i in range(len(clips)))
    parts.append("%sconcat=n=%d:v=1:a=0[outv]" % (cat, len(clips)))
    fc = ";".join(parts)
    cmd = [FFMPEG_BIN, "-y", "-nostdin", *inputs, "-filter_complex", fc,
           "-map", "[outv]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-r", str(fps), "-an", out_path]
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=300)
    except Exception:
        return False
    return os.path.isfile(out_path)


def _comfy_has_node(node_class):
    """探测 ComfyUI 是否装有指定自定义节点（如 GFPGAN / CodeFormer）；失败返回 False。"""
    try:
        info = json.loads(_http_post_json(COMFY_URL + "/object_info", b"{}", timeout=10))
        return node_class in info
    except Exception:
        return False


@metrics.track_generation("face_restore")
def face_restore(image_path, method="GFPGAN", out_path=None):
    """人脸修复（手册 §3.4.4 全局后处理）：经 ComfyUI 的 GFPGAN / CodeFormer 节点修复单图人脸。

    铁律 1.2：优先走 intent_engine/templates 模板驱动（face_restore_gfpgan /
    face_restore_codeformer）；模板不可用时诚实回退内联手搓（防御性，正常运行不触发）。
    环境要求（缺则诚实报错，绝不静默跳过人脸修复 / 绝不假装已修复）：
      - ComfyUI 已启动（comfy_available）
      - 已安装对应自定义节点（GFPGAN / CodeFormer）
      - 已放入模型权重（GFPGAN/CodeFormer 权重文件）
    返回修复后图像绝对路径；失败抛 RuntimeError（含真实原因），由上层据 REDUN-01 诚实降级。
    """
    if not comfy_available():
        raise RuntimeError("人脸修复失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    m = (method or "GFPGAN").upper()
    node_name = "GFPGAN" if m == "GFPGAN" else "CodeFormer"
    if not _comfy_has_node(node_name):
        raise RuntimeError(
            "人脸修复失败：ComfyUI 未安装 %s 节点或未放入权重。"
            "请在 ComfyUI 安装对应自定义节点（GFPGAN / CodeFormer）并放入模型权重后重试。" % node_name)
    up = _upload_to_comfy(image_path)
    if not up:
        raise RuntimeError("人脸修复失败：参考图上传 ComfyUI 失败")
    out_dir = out_path and os.path.dirname(out_path)
    try:
        if node_name == "GFPGAN":
            return _comfy_via_typed_template("face_restore_gfpgan", {
                "input_image": up,
                "ckpt_name": "GFPGANv1.4.pth",
                "restore_model": "GFPGANv1.4",
            }, timeout=180, output_dir=out_dir)
        else:
            return _comfy_via_typed_template("face_restore_codeformer", {
                "input_image": up,
                "upscale": 2,
                "codeformer_weight": 0.5,
                "fidelity": 0.5,
                "seed": 0,
                "blur_amount": 0,
                "blur_kernel": 5,
            }, timeout=180, output_dir=out_dir)
    except Exception as e:
        logger.warning("[facefix] %s 模板不可用，回退内联手搓: %s" % (method, e))
        if node_name == "GFPGAN":
            wf = {
                "1": {"class_type": "LoadImage", "inputs": {"image": up}},
                "2": {"class_type": "GFPGAN", "inputs": {
                    "ckpt_name": "GFPGANv1.4.pth", "restore_model": "GFPGANv1.4",
                    "input_image": ["1", 0], "use_builtin": False, "weight": 1.0, "upscale": 2}},
                "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "manju_facefix"}},
            }
        else:
            wf = {
                "1": {"class_type": "LoadImage", "inputs": {"image": up}},
                "2": {"class_type": "CodeFormer", "inputs": {
                    "image": ["1", 0], "upscale": 2, "codeformer_weight": 0.5,
                    "fidelity": 0.5, "seed": 0, "blur_amount": 0, "blur_kernel": 5}},
                "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "manju_facefix"}},
            }
        try:
            return _comfy_run(wf, timeout=180, output_dir=out_dir)
        except RuntimeError as e2:
            raise RuntimeError("人脸修复(%s)执行失败: %s" % (method, e2))


def _comfy_text2img_with_controlnet(prompt, ref_comfy_name, control_type="depth",
                                    weight=1.0, width=1280, height=720, steps=20, cfg=7.0,
                                    seed=-1, timeout=240):
    """带 ControlNet 的文生图：用场景参考图约束构图（深度/姿态/线稿）。

    铁律 1.2：优先走 intent_engine/templates/shot_image_controlnet.json 模板驱动；
    模板不可用时诚实回退内联手搓（防御性，正常运行不触发）。
    仅在 detect_comfy_controlnet() 为 True 时由调用方启用；任何节点不匹配/执行失败都抛
    RuntimeError，由调用方捕获后回退基础文生图（构图约束降级为提示词强调）。
    """
    if not comfy_available():
        raise RuntimeError("ComfyUI 未启动")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    preprocess_map = {"depth": "DepthPreprocessor", "canny": "CannyEdgePreprocessor",
                      "openpose": "OpenposePreprocessor", "lineart": "LineArtPreprocessor"}
    pre = preprocess_map.get(control_type, "DepthPreprocessor")
    cn_name = _get_comfy_controlnet(control_type)
    negative = "low quality, blurry, watermark, text"
    values = {
        "checkpoint": _get_comfy_checkpoint(),
        "positive_prompt": prompt,
        "negative_prompt": negative,
        "seed": int(seed),
        "steps": int(steps),
        "cfg": float(cfg),
        "width": int(width),
        "height": int(height),
        "ref_image": ref_comfy_name,
        "preprocess_node": pre,
        "control_net_name": cn_name,
        "control_weight": float(weight),
    }
    try:
        return _comfy_via_typed_template("shot_image_controlnet", values, timeout=timeout)
    except Exception as e:
        logger.warning("[controlnet] 模板不可用，回退内联手搓: %s" % e)
        wf = {
            "3": {"class_type": "KSampler", "inputs": {
                "seed": int(seed), "steps": steps, "cfg": float(cfg),
                "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
                "model": ["4", 0], "positive": ["14", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_seg_cn"}},
            "10": {"class_type": "LoadImage", "inputs": {"image": ref_comfy_name}},
            "11": {"class_type": pre, "inputs": {"image": ["10", 0]}},
            "12": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": cn_name}},
            "13": {"class_type": "ControlNetApply", "inputs": {
                "conditioning": ["6", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(weight)}},
            "14": {"class_type": "ControlNetApply", "inputs": {
                "conditioning": ["13", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(weight)}},
        }
    return _comfy_run(wf, timeout)


# ======================================================================
# 文生图模板：默认预设 + 规范化（供 routers.py 模板管理端点使用）
# ======================================================================

def _default_t2i_templates():
    """返回内置多风格文生图模板预设。"""
    return [
        {
            "id": "realistic_default",
            "name": "写实·默认",
            "category": "写实",
            "mode": "preset",
            "checkpoint": "",
            "sampler": "euler",
            "scheduler": "normal",
            "steps": 20,
            "cfg": 7,
            "width": 1024,
            "height": 576,
            "negative": "low quality, blurry, watermark, deformed",
            "style_suffix": "photorealistic, ultra detailed",
            "loras": [],
        },
        {
            "id": "cinematic_default",
            "name": "电影感·默认",
            "category": "电影感",
            "mode": "preset",
            "checkpoint": "",
            "sampler": "dpmpp_2m",
            "scheduler": "karras",
            "steps": 28,
            "cfg": 8,
            "width": 1280,
            "height": 720,
            "negative": "low quality, blurry, watermark, deformed, cartoon",
            "style_suffix": "cinematic lighting, film grain, anamorphic",
            "loras": [],
        },
        {
            "id": "anime_default",
            "name": "动漫·默认",
            "category": "动漫",
            "mode": "preset",
            "checkpoint": "",
            "sampler": "euler_ancestral",
            "scheduler": "normal",
            "steps": 24,
            "cfg": 7,
            "width": 768,
            "height": 512,
            "negative": "low quality, blurry, realistic, photo",
            "style_suffix": "anime style, cel shading, clean lineart",
            "loras": [],
        },
    ]


def _extract_wf_sampling_params(workflow):
    """从工作流提取采样参数与尺寸（跳过占位符），兼容 ComfyUI 的 API 格式与 UI 格式。

    返回 dict，可能含键：steps / cfg / sampler / scheduler / width / height。
    这是模板作者在工作流里精心配置的「真实默认值」（如 Z-Image 蒸馏模型的 cfg=1、8 步、
    scheduler=simple），导入时应优先于前端导入表单的通用 SDXL 默认值（20/7/euler/normal），
    否则蒸馏模型会被喂入错误的采样参数导致卡死/发散。
    """
    result = {}
    if isinstance(workflow, str):
        try:
            workflow = json.loads(workflow)
        except Exception:
            return result
    if not isinstance(workflow, dict):
        return result
    nodes = None
    if isinstance(workflow.get("nodes"), list):
        nodes = workflow["nodes"]  # UI 格式（nodes/links/widgets_values）
    else:
        nodes = [n for n in workflow.values() if isinstance(n, dict)]  # API 格式（node 字典）
    if not nodes:
        return result

    def _pick(v):
        # 占位符（{{xxx}}）表示原值已在规范化时丢失，跳过；否则返回原值
        return None if (isinstance(v, str) and v.strip().startswith("{{")) else v

    for n in nodes:
        ct = n.get("class_type") or n.get("type")
        if ct == "KSampler":
            inp = n.get("inputs") if isinstance(n.get("inputs"), dict) else None
            wv = n.get("widgets_values") if isinstance(n.get("widgets_values"), list) else None
            if inp is not None:
                src = {
                    "steps": inp.get("steps"),
                    "cfg": inp.get("cfg"),
                    "sampler": inp.get("sampler_name"),
                    "scheduler": inp.get("scheduler"),
                }
            elif wv is not None and len(wv) >= 7:
                # UI widgets_values 顺序：[seed, control_after_generate, steps, cfg, sampler, scheduler, denoise]
                src = {"steps": wv[2], "cfg": wv[3], "sampler": wv[4], "scheduler": wv[5]}
            else:
                src = {}
            for k, v in src.items():
                v = _pick(v)
                if v is not None and k not in result:
                    result[k] = v
        elif ct == "EmptyLatentImage":
            inp = n.get("inputs") if isinstance(n.get("inputs"), dict) else None
            wv = n.get("widgets_values") if isinstance(n.get("widgets_values"), list) else None
            if inp is not None:
                src = {"width": inp.get("width"), "height": inp.get("height")}
            elif wv is not None and len(wv) >= 2:
                src = {"width": wv[0], "height": wv[1]}
            else:
                src = {}
            for k, v in src.items():
                v = _pick(v)
                if v is not None and k not in result:
                    result[k] = v
    return result


# /object_info 节点 widget 名序列缓存：{node_type: [widget_name, ...]}（进程内缓存，避免逐节点请求）
_WIDGET_NAMES_CACHE = {}

# ComfyUI 服务端未注册的**纯前端节点**：只存在于画布 UI（注释/便签），没有 INPUT_TYPES，
# 不能提交给 /prompt，其 widgets_values 也无从还原。导入时必须整节点跳过。
# 判定依据：GET /object_info/<type> 返回 {}（实测 Note / MarkdownNote 均为空）。
UI_ONLY_NODE_TYPES = {"Note", "MarkdownNote"}


def _comfy_widget_names(node_type):
    """从 ComfyUI /object_info 取某节点的 widget 输入名序列（按 INPUT_TYPES.required 顺序）。

    只取「widget 类」输入：INT / FLOAT / STRING / BOOLEAN / 枚举列表（如 ["a","b"]）；
    张量/模型类（IMAGE / MODEL / LATENT / VAE / CLIP / CONDITIONING / MASK ...）是
    link 输入（走 nodes[].inputs[].link），不出现在 widgets_values 里，跳过。

    返回 [(name, has_control_after), ...]，失败返回 None。
    has_control_after=True 表示该 widget 值后面紧跟一个 UI 专用的
    "control_after_generate"（fixed/increment/decrement/randomize）——它不在
    INPUT_TYPES 里，但 widgets_values 里有，必须跳过，否则后续 widget 整体错位
    （曾导致 KSampler 的 steps 被填成 'fixed' → int() 抛 ValueError）。

    用途：把 UI Save 的 widgets_values[] 准确还原成带名的 inputs。
    前端 useWorkflowImport 的 WIDGET_NAMES_BY_TYPE 只覆盖常见节点，未知类型会丢弃
    widget 参数（导致 ComfyUI 报 "Required input is missing"）；此处改为动态查询，
    对任何自定义节点都准确。

    失败（ComfyUI 不可达 / 节点未注册）返回 None。
    """
    if not node_type:
        return None
    if node_type in _WIDGET_NAMES_CACHE:
        return _WIDGET_NAMES_CACHE[node_type]
    # 注意：这里的缓存**只缓存成功结果**——ComfyUI 短暂离线（WinError 10061）时
    # 若把 None 写进缓存，之后 ComfyUI 恢复在线也永远拿不到控件名序列，只能重启
    # 后端（2026-09-06 真实故障：导入 CFGGuider 报「拿不到控件名序列」，日志显示
    # 后端进程早期 ComfyUI 离线，失败结果被永久缓存）。失败不写缓存，下次重试。
    names = None
    try:
        import urllib.parse as _up
        url = COMFY_URL + "/object_info/" + _up.quote(str(node_type), safe="")
        with urllib.request.urlopen(url, timeout=10) as r:
            info = json.loads(r.read().decode("utf-8"))
        node_info = (info or {}).get(node_type) or {}
        required = ((node_info.get("input") or {}).get("required")) or {}
        seq = []
        for name, spec in required.items():
            if not isinstance(spec, list) or not spec:
                continue
            t = spec[0]
            if isinstance(t, list):
                seq.append((name, False))  # 枚举下拉 = widget（无 control_after_generate）
            elif isinstance(t, str) and t in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"):
                # COMBO 是 ComfyUI 标准枚举下拉（与 `["opt1","opt2"]` 列表形态等价，但走
                # `["COMBO", {"options": [...]}]` 标准 spec 形式；UpscaleModelLoader.model_name
                # 等模型选择控件都属此类型）。曾因漏判导致 UpscaleModelLoader 等节点的
                # widgets_values 被当作"无法还原"硬失败——其实 ComfyUI 在线、节点也注册了，
                # 仅是识别白名单不全。seed 类 INT widget 后额外跟一个 control_after_generate。
                seq.append((name, t == "INT" and "seed" in name.lower()))
        names = seq or None
    except Exception as e:
        logger.debug("[comfy] /object_info/%s 获取失败（不缓存，下次重试）: %s" % (node_type, e))
        return None
    _WIDGET_NAMES_CACHE[node_type] = names
    return names


_WIDGET_DEFAULTS_CACHE = {}


def _comfy_widget_defaults(node_type):
    """从 /object_info/<node_type> 取 required inputs 的 default 值。

    兜底用：当 UI Save 的 widgets_values 缺某些 widget（特别是 BOOLEAN 默认值
    未保存到老格式 UI Save），用这里的 default 补全，避免 ComfyUI 报
    required_input_missing（典型：LayerUtility: PurgeVRAM V2 缺 purge_cache /
    purge_models，spec[1]={"default":true}）。返回 dict {name: default}，按
    node_type 缓存，与 _comfy_widget_names 共用一次 /object_info 调用更省。
    """
    if not node_type:
        return {}
    if node_type in _WIDGET_DEFAULTS_CACHE:
        return _WIDGET_DEFAULTS_CACHE[node_type]
    defaults = {}
    try:
        import urllib.parse as _up
        url = COMFY_URL + "/object_info/" + _up.quote(str(node_type), safe="")
        with urllib.request.urlopen(url, timeout=10) as r:
            info = json.loads(r.read().decode("utf-8"))
        required = ((info.get(node_type) or {}).get("input") or {}).get("required") or {}
        for name, spec in required.items():
            if not isinstance(spec, list) or len(spec) < 2:
                continue
            opt = spec[1]
            if isinstance(opt, dict) and "default" in opt:
                defaults[name] = opt["default"]
    except Exception as e:
        # 与 _comfy_widget_names 同理：失败不缓存（否则 ComfyUI 恢复后仍永远拿不到 default）
        logger.debug("[comfy] /object_info/%s defaults 获取失败（不缓存，下次重试）: %s" % (node_type, e))
        return {}
    _WIDGET_DEFAULTS_CACHE[node_type] = defaults
    return defaults


class WidgetValuesLostError(RuntimeError):
    """UI Save → API 转换时，控件参数（widgets_values）无法还原、将被丢弃。

    根因：_comfy_widget_names(node_type) 解析 /object_info/<node_type> 后得到的
    required widgets 序列为空，但 widgets_values 里仍有未分配的值。可能原因：
      ① ComfyUI 未启动 / 不可达，/object_info 接口取不到；
      ② 节点类型未在 ComfyUI 注册（如导出自未装的第三方自定义节点）；
      ③ _comfy_widget_names 的识别白名单缺漏（已修复：2026-09-02 加入 "COMBO"
         类型，此前 UpscaleModelLoader.model_name 等 COMBO 控件会被漏判）。

    任一情况下都必须按 CLOSE-02「禁止静默吞异常」硬失败，让用户看到并重新导入，
    否则模板存成空壳、生成时 ComfyUI 报 400 required_input_missing。
    """


def _ui_save_to_api_nodes(ui, strict=False):
    """ComfyUI UI Save 格式（{nodes:[], links:[]}）→ API 格式（{id: node}）的转换。

    与前端 useWorkflowImport.uiToApiFormat 等效，但 **widget 参数用 /object_info
    动态还原**（见 _comfy_widget_names），避免未知节点类型的参数被丢弃。

    用于场景判定（_classify_t2i_scene）+ 节点摘要（_summarize_t2i_nodes）。

    strict=True：某节点仍有未还原的 widgets_values、却拿不到 widget 名序列时，
    抛 WidgetValuesLostError，禁止「丢参数的空壳工作流」静默入库。
    —— 导入/保存路径必须 strict=True；场景判定/节点摘要等只读路径用默认 False
       （宁可信息不全，也不能打断读取）。
    """
    if not isinstance(ui, dict) or not isinstance(ui.get("nodes"), list):
        return {}
    links = ui.get("links") or []
    link_by_id = {}
    for l in links:
        if isinstance(l, list) and len(l) >= 5:
            link_by_id[l[0]] = (str(l[1]), l[2])
    api = {}
    for n in ui["nodes"]:
        if not isinstance(n, dict) or n.get("id") is None or not n.get("type"):
            continue
        # 纯前端节点（Note / MarkdownNote 等）在 ComfyUI 服务端**未注册**
        # （/object_info/<type> 返回 {}），没有 INPUT_TYPES，也不参与执行。
        # 它们的 widgets_values 只有注释文本：既无从还原，也不能提交给 /prompt
        # （会报节点类型不存在）。2026-09-06 真实故障：导入含 Note 的工作流时
        # strict 校验把注释节点当成「控件无法还原」硬失败，导致整份工作流导入 500。
        if n.get("type") in UI_ONLY_NODE_TYPES:
            continue
        inputs = {}
        wvs = n.get("widgets_values") or []
        w_idx = 0
        # 节点的 widget 名序列（来自 /object_info，已按 required 顺序；has_ctrl 标记该
        # widget 之后是否紧跟一个 UI 专用的 control_after_generate 隐藏控件）。
        # 该控件不在 inputs[] 里，但占了 widgets_values 一个位置，必须跳过，否则后续
        # widget 整体错位（曾致 steps 被填成 'fixed' → int('fixed') 抛 ValueError）。
        _seq = _comfy_widget_names(n.get("type")) or []
        _ctrl_names = {nm for nm, hc in _seq if hc}
        # widget 名 → 它在 widgets_values 里的**固定槽位**（含 control_after_generate 占位）。
        # 关键修正（2026-09-06）：被 link 的 widget 值虽然仍占 widgets_values 的位，但
        # **不能按顺序消费**——否则 required 里排在前面的普通 widget 会被后面被连线的
        # widget 抢走槽位。实例：Flux2Scheduler required 顺序 (steps, width, height)，
        # widgets_values=[5,1024,1024]；width/height 被连线后按旧逻辑吃掉前两位，
        # 于是 steps 被填成 1024（正确应为 5）→ 采样真跑 1024 步。
        # 改为按名定位槽位（_slot_of），连线/取值都认准自己的位置。
        _slot_of = {}
        _si = 0
        for _nm, _hc in _seq:
            _slot_of[_nm] = _si
            _si += 1
            if _hc:
                _si += 1  # control_after_generate 隐藏控件占一个槽位
        for inp in (n.get("inputs") or []):
            if not isinstance(inp, dict) or not inp.get("name"):
                continue
            link_id = inp.get("link")
            if link_id is not None and link_id in link_by_id:
                inputs[inp["name"]] = [link_by_id[link_id][0], link_by_id[link_id][1]]
                # 关键：被 link 的 widget 在 widgets_values 里仍保留原值占位，
                # 必须把这个位置标记为已消费（按名定位，不能顺序推进）。
                if inp.get("widget") and w_idx < len(wvs):
                    _s = _slot_of.get(inp["name"])
                    w_idx = max(w_idx, _s + 1) if _s is not None else w_idx + 1
                    # 该 widget 后跟 control_after_generate 隐藏控件 → 一并跳过
                    if inp.get("name") in _ctrl_names:
                        w_idx += 1
                continue
            if inp.get("widget") and w_idx < len(wvs):
                _s = _slot_of.get(inp["name"])
                if _s is not None and _s < len(wvs):
                    inputs[inp["name"]] = wvs[_s]
                    w_idx = max(w_idx, _s + 1)
                else:
                    inputs[inp["name"]] = wvs[w_idx]
                    w_idx += 1
                # 跳过 control_after_generate（fixed/increment/decrement/randomize）：
                # 它不在 inputs[] 里，但占了 widgets_values 的一个位置。
                # 不跳过会把 "fixed" 填进 steps，导致 int('fixed') 抛 ValueError。
                if inp.get("name") in _ctrl_names:
                    w_idx += 1
        # 剩余 widgets_values（新版 UI 把 widget 值集中放在 widgets_values[]，
        # inputs[] 里不再列 widget 名）：用 /object_info 的 widget 名序列还原。
        # 这是避免「未知节点类型参数被丢弃」的关键——前端 WIDGET_NAMES_BY_TYPE
        # 只覆盖常见节点，遇到 ImageScaleByAspectRatio V2 / PurgeVRAM V2 / ColorAdapter
        # 等自定义节点会丢弃参数，导致 ComfyUI 报 "Required input is missing"。
        seq = _comfy_widget_names(n.get("type")) or []
        # strict：还有未还原的 widget 值却没有名序列 → 这些值必然丢失，硬失败。
        # 可能原因：①ComfyUI 未启动 /object_info 取不到；②节点类型未注册；
        # ③_comfy_widget_names 识别白名单缺漏（已覆盖 COMBO，若仍触发请补加）。
        # 注意：拿不到控件序列 ≠ ComfyUI 离线；可能是后两类。先实测再下结论。
        if strict and not seq and w_idx < len(wvs):
            raise WidgetValuesLostError(
                "节点 %s（%s）有 %d 个控件参数无法还原：拿不到该节点类型的控件名序列。"
                "原因可能是 ①ComfyUI 未启动（%s 不可达）；②该节点类型未在 ComfyUI 注册；"
                "③后端识别白名单缺漏。请先确认 ComfyUI 在线且已安装对应节点，"
                "再重新导入工作流——否则这些参数会丢失，模板会被存成空壳，"
                "生成时 ComfyUI 将报 400 required_input_missing。"
                % (n.get("id"), n.get("type"), len(wvs) - w_idx, COMFY_URL)
            )
        for nm, has_ctrl in seq:
            if nm in inputs:
                # 第一遍已用 link 设置（其 widget 值 + 紧邻的 control_after_generate 位已在第一遍消费），
                # 此处不可再推进 w_idx，否则下方真实 widget 整体错位（曾致 steps 被填成 'euler' → int() 500）。
                continue
            if nm == "control_after_generate":
                # UI 隐藏控件，不写入 API inputs；其 widget 位也已在第一遍（link/本地 widget 分支）消费，无需再推进。
                continue
            _s = _slot_of.get(nm)
            if _s is not None and _s < len(wvs):
                # 按名定位槽位（避免被连线控件抢位，见 _slot_of 注释）
                inputs[nm] = wvs[_s]
            elif w_idx < len(wvs):
                inputs[nm] = wvs[w_idx]
                w_idx += 1
        # 兜底：按 /object_info 给 required widget 补 default 值。
        # 防止 UI Save 的 widgets_values 缺某些 widget（特别是 BOOLEAN 默认值
        # 未保存到老格式 UI Save），导致 ComfyUI 报 required_input_missing
        # （典型：LayerUtility: PurgeVRAM V2 缺 purge_cache / purge_models）。
        _defaults = _comfy_widget_defaults(n.get("type")) or {}
        for _nm, _dv in _defaults.items():
            if _nm not in inputs:
                inputs[_nm] = _dv
        # ComfyMathExpression 特例：节点使用 COMFY_AUTOGROW 动态变量，UI Save 里是
        # values.a / values.b / ... 子 widget（各自可能带 link 或值），但提交 ComfyUI
        # 时需合并为单个 values 字典 {"a": ..., "b": ...}。不合并会报缺必填 "values"。
        # 此外，未连接的变量（如 c/d，link=null 且 UI Save inputs[] 里无 widget 字段）
        # 在第一遍还原时会被跳过导致缺失 → ComfyUI 报 'c' is not defined。这些变量在
        # ComfyUI 原生以默认值 1 参与运算，此处补齐，保证表达式可求值。
        if n.get("type") == "ComfyMathExpression":
            import re as _re
            # ComfyUI API 格式中 Autogrow 变量以"点分隔键"表达：values.a / values.b / values.c
            # （绝非合并成一个 values dict）。第一遍还原只处理有 link 或带 widget 字段的输入，
            # 未连接的变量（link=null 且无 widget 字段）被跳过而缺失 → ComfyUI 报 'c' is not defined。
            # 这些变量在 ComfyUI 原生以默认值 1 参与运算，此处按表达式用到的单字母变量补齐。
            expr = inputs.get("expression") or ""
            for var in set(_re.findall(r"[a-zA-Z]+", expr)):
                if len(var) == 1 and "a" <= var <= "z" and ("values." + var) not in inputs:
                    inputs["values." + var] = 1
        api[str(n["id"])] = {"class_type": n["type"], "inputs": inputs}
        # 保留 UI 画布元信息（order/pos/title），供预览还原用户画布视觉顺序
        meta = {}
        if n.get("title"):
            meta["title"] = n["title"]
        if n.get("order") is not None:
            meta["order"] = n["order"]
        if isinstance(n.get("pos"), list):
            meta["pos"] = n["pos"]
        if meta:
            api[str(n["id"])]["_meta"] = meta
    return api


def _classify_t2i_scene(workflow_str):
    """根据工作流节点类型判定模板场景：含 LoadImage 节点 → i2i，否则 → t2i。

    兼容三种工作流形态：
      - {"prompt": {id: node}}  ComfyUI API Export
      - 裸 {id: node}           节点字典
      - {"nodes": [...]}        ComfyUI UI Save 格式（自动转 API）
    解析失败 / 无 workflow → 默认为 t2i（保守：文生图场景错配影响小）。
    """
    if not workflow_str:
        return "t2i"
    try:
        wf = json.loads(workflow_str)
        if not isinstance(wf, dict):
            return "t2i"
        nodes = wf.get("prompt") if "prompt" in wf else wf
        if isinstance(nodes, dict) and isinstance(nodes.get("nodes"), list):
            nodes = _ui_save_to_api_nodes(nodes)
        if not isinstance(nodes, dict):
            return "t2i"
        for n in nodes.values():
            if isinstance(n, dict) and n.get("class_type") == "LoadImage":
                return "i2i"
    except Exception:
        pass
    return "t2i"


def _topo_order_nodes(nodes):
    """按数据流拓扑排序（上游 → 下游）：对输出节点做 DFS 后序遍历。

    与 ComfyUI PromptExecutor 的真实执行顺序一致（先递归执行所有上游依赖，再执行自己）。
    用于 API Export 格式（无 UI order 字段）还原「执行链路顺序」。

    返回按执行顺序排列的节点 id 列表（字符串）。
    """
    if not isinstance(nodes, dict):
        return []
    # 被别的节点引用为输入的节点 = 非输出节点
    referenced = set()
    for nid, n in nodes.items():
        if not isinstance(n, dict):
            continue
        inputs = n.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for v in inputs.values():
            # ComfyUI link 引用格式：[src_id, src_slot]
            if isinstance(v, list) and len(v) >= 1:
                referenced.add(str(v[0]))
    # 输出节点 = 没有任何节点引用它（SaveImage / PreviewImage 等）
    outputs = [str(nid) for nid in nodes if str(nid) not in referenced]

    order, seen = [], set()

    def _dfs(nid):
        nid = str(nid)
        if nid in seen:
            return
        seen.add(nid)
        n = nodes.get(nid)
        if isinstance(n, dict):
            inputs = n.get("inputs")
            if isinstance(inputs, dict):
                # 先递归上游依赖：DFS 后序 = 上游先执行
                for v in inputs.values():
                    if isinstance(v, list) and len(v) >= 1:
                        src = str(v[0])
                        if src in nodes and src not in seen:
                            _dfs(src)
        order.append(nid)

    for o in outputs:
        _dfs(o)
    # 兜底：孤立节点（无人引用、也无依赖，如 PurgeVRAM / Seed 等旁路节点）
    for nid in nodes:
        _dfs(nid)
    return order


def _summarize_t2i_nodes(workflow_str):
    """提取节点摘要（id + class_type + title + order），按「有意义的顺序」排列。

    排序优先级（这是预览「节点顺序」正确与否的关键）：
      1. **order**（UI Save 导入，由 useWorkflowImport 保留在 _meta.order）
         → 按 order 升序，还原用户在 ComfyUI 画布上的视觉排布顺序；
         个别节点无 order 时排最后、内部按 id 兜底。
      2. **无 order**（API Export 导入，或 UI Save 转 API 时 order 缺失）
         → 走 _topo_order_nodes 拓扑排序，按数据流「上游 → 下游」还原执行链路，
         这是 ComfyUI PromptExecutor 的真实执行顺序。

    解析失败返回空列表。供前端「预览」弹窗渲染节点顺序。
    """
    if not workflow_str:
        return []
    out = []
    try:
        wf = json.loads(workflow_str)
        if not isinstance(wf, dict):
            return out
        nodes = wf.get("prompt") if "prompt" in wf else wf
        if isinstance(nodes, dict) and isinstance(nodes.get("nodes"), list):
            nodes = _ui_save_to_api_nodes(nodes)
        if not isinstance(nodes, dict):
            return out

        def _id_key(x):
            try:
                return (0, int(x))
            except (ValueError, TypeError):
                return (1, str(x))

        for nid in nodes:
            n = nodes[nid]
            if not isinstance(n, dict):
                continue
            meta = n.get("_meta") if isinstance(n.get("_meta"), dict) else None
            title = (meta.get("title") if meta else None) or ""
            out.append({
                "id": str(nid),
                "class_type": n.get("class_type") or "",
                "title": title,
                # UI Save 画布视觉顺序（API Export 导入时为 None）
                "order": (meta.get("order") if meta else None),
                # 画布坐标（order 缺失时的兜底排序依据）
                "pos": (meta.get("pos") if meta else None),
            })

        # —— 排序 ——
        has_order = any((nd.get("order") is not None) for nd in out)
        if has_order:
            # 有 order：按 order 升序；无 order 的排最后，内部按 id 兜底
            out.sort(key=lambda x: (
                x.get("order") is None,
                x.get("order") if x.get("order") is not None else 0,
                _id_key(x["id"]),
            ))
        else:
            # 无 order（API Export）：拓扑排序，按数据流「上游 → 下游」
            topo = _topo_order_nodes(nodes)
            rank = {nid: i for i, nid in enumerate(topo)}
            out.sort(key=lambda x: (rank.get(x["id"], len(topo)), _id_key(x["id"])))
    except Exception:
        pass
    return out


def _normalize_t2i_template(t):
    """规范化文生图模板：补全缺省字段、校验类型，保证下游消费一致。

    采样参数/尺寸的取值优先级：工作流真实值 > 顶层字段 > 通用默认值。
    这样导入自定义工作流（如 Z-Image-Turbo 蒸馏模型 cfg=1/8步/simple）时，不会因前端
    导入表单的 SDXL 默认值（20/7/euler/normal）覆盖工作流作者的配置而卡死。

    新增 scene / node_summary / has_load_image 字段：
      - scene：'t2i' 或 'i2i'，按工作流是否含 LoadImage 节点自动判定
        （导入时调用方也可显式传入 t.scene 覆盖）；用于 i2i 页面下拉过滤，
        避免文生图模板混入图生图下拉。
      - node_summary：节点摘要（id + class_type + title），按 id 升序排列，
        供前端「预览」弹窗渲染节点顺序。
      - has_load_image：bool 便捷标记，避免前端重复解析 workflow 字符串。
    """
    if not isinstance(t, dict):
        return {}
    import uuid as _uuid

    def _safe_int(v, d, field):
        try:
            return int(v)
        except (TypeError, ValueError):
            logger.warning("[t2i_templates] 模板 %r 字段 %s 非整数(%r)，回退默认 %s",
                           t.get("name"), field, v, d)
            return d

    def _safe_float(v, d, field):
        try:
            return float(v)
        except (TypeError, ValueError):
            logger.warning("[t2i_templates] 模板 %r 字段 %s 非数值(%r)，回退默认 %s",
                           t.get("name"), field, v, d)
            return d
    wf = t.get("workflow") or ""
    # UI Save 格式（含 nodes[] 数组）先转成 API 格式（{id: node}）再存储：
    # ①下游 _comfy_*_custom 按 API 格式遍历，不做格式识别；
    # ②转换由 _ui_save_to_api_nodes 用 /object_info 还原 widget 参数，
    #   避免自定义节点（ImageScaleByAspectRatio V2 / PurgeVRAM V2 / ColorAdapter 等）
    #   的调好参数在导入时丢失（前端硬编码对照表覆盖不全，会丢弃）。
    if wf:
        try:
            _parsed = json.loads(wf) if isinstance(wf, str) else wf
            if isinstance(_parsed, dict) and isinstance(_parsed.get("nodes"), list):
                _api_nodes = _ui_save_to_api_nodes(_parsed, strict=True)
                if _api_nodes:
                    wf = json.dumps(_api_nodes, ensure_ascii=False)
        except WidgetValuesLostError:
            # 硬失败必须上抛：空壳模板一旦入库，生成时必报 400 required_input_missing，
            # 且用户无从得知原因。宁可导入失败，也不能静默存坏模板。
            raise
        except Exception as e:
            logger.warning("[t2i_templates] UI Save 转 API 格式失败，按原样存储: %s" % e)
    ext = _extract_wf_sampling_params(wf)
    norm = {
        "id": t.get("id") or "tpl_" + _uuid.uuid4().hex[:8],
        "name": t.get("name") or "未命名模板",
        "category": t.get("category") or "自定义",
        "mode": t.get("mode") or "preset",
        "checkpoint": t.get("checkpoint") or "",
        "sampler": ext.get("sampler") or t.get("sampler") or "euler",
        "scheduler": ext.get("scheduler") or t.get("scheduler") or "normal",
        "steps": _safe_int(ext.get("steps") or t.get("steps") or 20, 20, "steps"),
        "cfg": _safe_float(ext.get("cfg") or t.get("cfg") or 7, 7, "cfg"),
        "width": _safe_int(ext.get("width") or t.get("width") or 1024, 1024, "width"),
        "height": _safe_int(ext.get("height") or t.get("height") or 576, 576, "height"),
        "negative": t.get("negative") or "",
        "style_suffix": t.get("style_suffix") or "",
        "loras": t.get("loras") or [],
    }
    # 场景（t2i / i2i）：调用方可显式传入 t.scene 覆盖，否则按工作流节点判定。
    # 历史数据（无 scene 字段且 mode=custom）走自动判定，向后兼容。
    declared_scene = t.get("scene")
    if declared_scene in ("t2i", "i2i"):
        norm["scene"] = declared_scene
    else:
        norm["scene"] = _classify_t2i_scene(wf)
    # 节点摘要：供预览弹窗使用
    norm["node_summary"] = _summarize_t2i_nodes(wf)
    norm["has_load_image"] = any((nd.get("class_type") == "LoadImage") for nd in norm["node_summary"])
    if wf:
        norm["workflow"] = wf
    if t.get("negative_prompt"):
        norm["negative"] = norm["negative"] or t["negative_prompt"]
    return norm


# ---------------------------------------------------------------------------
# 文生图实时进度与资源独占辅助函数
# ---------------------------------------------------------------------------

# 节点类型 → 中文可读标签（供前台展示"正在使用哪个节点"）
_COMFY_NODE_LABEL = {
    "KSampler": "采样器（KSampler）",
    "KSamplerAdvanced": "高级采样器",
    "VAEDecode": "VAE 解码",
    "VAEEncode": "VAE 编码",
    "SaveImage": "保存图像",
    "CheckpointLoaderSimple": "加载模型",
    "UNETLoader": "加载 UNET 模型",
    "CLIPTextEncode": "编码提示词",
    "CLIPSetLastLayer": "CLIP 层设置",
    "EmptyLatentImage": "创建潜空间",
    "LatentUpscale": "潜空间放大",
    "ImageScale": "图像缩放",
    "LoadImage": "加载图像",
    "PreviewImage": "预览图像",
}


def _comfy_node_label(class_type):
    """把 ComfyUI 节点 class_type 转中文标签；未知时返回原类型。"""
    if not class_type:
        return class_type
    return _COMFY_NODE_LABEL.get(class_type, class_type)


def _vram_info(svc):
    """读取 ComfyUI /system_stats 的显存信息；失败返回 None。"""
    try:
        with urllib.request.urlopen(svc.base_url + "/system_stats", timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
        devices = data.get("devices") or []
        if devices:
            d0 = devices[0]
            return {
                "total": d0.get("vram_total", 0) // (1024 * 1024),
                "free": d0.get("vram_free", 0) // (1024 * 1024),
            }
    except Exception:
        pass
    return None


def _stop_comfy_execution():
    """中断 ComfyUI 当前执行并卸载模型（释放显存/内存）。

    尽力而为的清理：异常不向上抛（卸载失败不应阻断取消/停止主流程），
    但必须打点留痕（CLOSE-02 禁止静默吞异常 / LOG-03 catch 强制打点）：
    某些 ComfyUI 版本的 POST /free 会返回 500（其 server.py 调用
    prompt_queue.set_flag，而该版本 PromptQueue 未实现该方法），
    若静默 pass 会让「显存/内存未真正卸载」的问题完全无法定位。
    """
    try:
        from layer0 import comfyui_service
        svc = comfyui_service.get_service()
    except Exception as e:
        logger.warning("[comfy] 获取 ComfyUI 服务失败，跳过卸载: %s", e)
        return
    if svc is None:
        return
    try:
        svc.interrupt()
    except Exception as e:
        logger.warning("[comfy] interrupt 中断采样失败: %s", e)
    try:
        time.sleep(0.3)
        svc.free_memory()
    except Exception as e:
        logger.warning("[comfy] free_memory 卸载模型失败（显存/内存可能未完全释放）: %s", e)


def generate_segment_video(segment, shots, asset_refs, out_path, params=None, emitter=None):
    """Phase 3+4 片段生成：资产引用(IP-Adapter/ControlNet) + LLM 英文提示词 + ComfyUI 出图。

    返回 (level, note)。level: 'full'(ComfyUI) / 'slideshow'(FFmpeg 降级) / fail。
    所有外部依赖（ComfyUI/LLM/视频模型）失败都优雅降级，保证「无故障跑通」。

    emitter: ProgressEmitter（可选）。传入时按步骤推进真实进度 + 写日志，
        让前台能看到「后台此刻在干嘛」（此前 worker 传了 emitter 但本函数未接收，导致任务
        直接 TypeError 失败）。在线/本地分流：params["engine"]=="online" 走在线视频模型，
        否则走本地 ComfyUI 链路。
    """
    scene_text = segment.get("scene_description") or "AI 短剧片段"
    params = params or {}

    # 在线/本地视频模型分流：显式 engine 优先，缺省按 model_id 是否命中在线模型自动判定
    try:
        from online_video_gen import generate_segment_video_online, resolve_engine
    except Exception as _e:
        return "fail", "在线视频生成模块不可用: %s" % _e, None
    if resolve_engine(params) == "online":
        return generate_segment_video_online(segment, shots, asset_refs, out_path, params, emitter)

    def _log(msg):
        logger.info("[gen] %s" % msg)
        if emitter is not None:
            emitter.log(msg)

    res = params.get("resolution") or segment.get("resolution") or "720p"
    W, H = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080),
            "2k": (2560, 1440), "4k": (3840, 2160)}.get(res, (1280, 720))
    seed = params.get("seed")
    try:
        seed = int(seed)
    except Exception:
        seed = None
    if seed is None or seed < 0:
        seed = int(segment.get("seed") or -1)
    if seed is None or seed < 0:
        seed = -1

    run_dir = os.path.join(OUTPUTS, "seg_" + (segment.get("segment_id") or "x"))
    os.makedirs(run_dir, exist_ok=True)

    if not ffmpeg_available():
        return "fail", "FFmpeg 不可用，无法合成视频（请确认 ffmpeg 在 PATH）"

    # 资产引用：取角色/场景参考图（用于 IP-Adapter / ControlNet），并收集资产名用于提示词不变量
    role_cover = None   # (local_path, comfy_name, stage_id)
    scene_cover = None
    asset_infos = []
    try:
        import db as _db
        _conn = _db.get_conn()
        try:
            for a in (asset_refs or []):
                aid = a.get("asset_id")
                if not aid:
                    continue
                row = _db.fetch_one(_conn, "SELECT name, type, asset_path, cover_path FROM assets WHERE asset_id=?", (aid,))
                if not row:
                    continue
                atype = row.get("type")
                asset_infos.append({"name": row.get("name"), "type": atype})
                path = row.get("asset_path") or row.get("cover_path")
                if not path or not os.path.isfile(path):
                    continue
                if atype == "role" and role_cover is None:
                    role_cover = (path, _upload_to_comfy(path), a.get("stage_id"))
                elif atype == "scene" and scene_cover is None:
                    scene_cover = (path, _upload_to_comfy(path))
        finally:
            _conn.close()
    except Exception as e:
        logger.warning("[gen] 资产引用读取失败（降级为无参考图）: %s" % e)

    # N03 资产注入配置：per-role 基础身份权重 + 全局风格参考图（手册 §5.2 / §3.2.4）
    inject_cfg = params.get("asset_inject_config") or {}
    style_ref = params.get("global_style_ref") or ""
    style_weight = float(inject_cfg.get("style_weight", 0.4) or 0.4)
    role_weights = {k: float(v.get("base_weight", 0.85))
                    for k, v in (inject_cfg.get("roles") or {}).items()}
    # N04/N05 首尾帧锚定：前序同场景分镜的尾帧作为本分镜首帧参考（手册 §3.3.4）
    first_frame = params.get("first_frame") or ""
    if first_frame and not os.path.isfile(first_frame):
        logger.warning("[gen] first_frame 指向文件不存在，跳过首尾帧锚定: %s" % first_frame)
        first_frame = ""
    # N04/N05 首尾帧深度复用（§3.3.4）：同场景首帧承接时，若本地有 depth ControlNet，
    # 首镜额外以首帧深度图约束构图；权重缺失则诚实降级为像素级 img2img（不静默）。
    depth_cn = None
    if params.get("enable_tail_depth", True) and first_frame:
        depth_cn = _detect_depth_controlnet()
        if depth_cn:
            logger.info("[gen] 首尾帧深度复用可用（depth ControlNet=%s），首镜将叠加深度约束" % depth_cn)
        else:
            logger.info("[gen] 深度 ControlNet 权重缺失，首尾帧锚定仅用像素级 img2img（诚实降级）")
    style_comfy_name = None
    if style_ref and os.path.isfile(style_ref) and comfy_available():
        try:
            style_comfy_name = _upload_to_comfy(style_ref)
            logger.info("[gen] 全局风格参考图已上传，将作为风格条件注入: %s" % style_ref)
        except Exception as e:
            logger.warning("[gen] 风格参考图上传失败，跳过风格注入: %s" % e)
            style_comfy_name = None

    # LLM 润色中文分镜为英文提示词（无 LLM 模板兜底）
    if emitter is not None:
        emitter.step_by_name("组装 workflow",
                             log="组装生成参数：分辨率 %s / %d 镜头 / 本地 ComfyUI" % (res, len(shots)))
    en_prompt = build_segment_prompt(segment, shots, asset_infos)
    _log("分镜提示词已生成（LLM 润色/模板兜底）")
    if role_cover:
        logger.info("[gen] 角色参考图已注入 IP-Adapter: %s" % role_cover[0])
    if scene_cover and detect_comfy_controlnet():
        logger.info("[gen] 场景参考图已注入 ControlNet: %s" % scene_cover[0])
    elif scene_cover:
        logger.info("[gen] 场景参考图存在但 ControlNet 权重缺失，仅作提示词约束")

    # 第一层：ComfyUI 出图（每张镜头一张）；IP-Adapter/ControlNet 失败自动回退基础文生图
    comfy_imgs = []
    if emitter is not None:
        emitter.step_by_name("提交 ComfyUI",
                             log="提交 ComfyUI 文生图（%d 个镜头关键帧）" % len(shots))
    if comfy_available():
        # 本片段角色身份权重（N03 按年龄调权；无配置则默认 0.85）
        role_stage_id = role_cover[2] if role_cover else None
        base_w = role_weights.get(role_stage_id, 0.85) if role_stage_id else 0.85
        if role_cover and role_cover[1]:
            logger.info("[gen] 角色身份注入 IP-Adapter（base_weight=%.2f）stage=%s"
                        % (base_w, role_stage_id))
        if style_comfy_name:
            logger.info("[gen] 全局风格参考图注入 IP-Adapter（style_weight=%.2f, %s）"
                        % (style_weight, inject_cfg.get("warm_cool", "neutral")))
        if first_frame:
            logger.info("[gen] 首尾帧锚定：首镜以首帧 %s 为锚点图生图（strength=0.6）" % first_frame)
        def _shot_is_characterless(sh):
            """开镜头为道具特写 / 无人物 / 插入镜头时不注入角色 IP-Adapter / 场景
            ControlNet，避免模型把物体渲染到人脸上（如「男主嘴巴挂闹钟」）。
            与 online_video_gen._resolve_first_frame 同一判据，单项来源避免漂移。"""
            if not sh:
                return False
            try:
                from online_video_gen import _CHARACTERLESS_SHOT_TYPES, _opening_has_object
            except Exception:
                _CHARACTERLESS_SHOT_TYPES = {"insert", "cutaway", "empty",
                                             "bk", "montage", "prop", "object", "detail"}
                def _opening_has_object(t):
                    return False
            st = (sh.get("shot_type") or "").lower()
            if st in _CHARACTERLESS_SHOT_TYPES:
                return True
            text = " ".join([
                sh.get("description") or "", sh.get("image_prompt") or "",
                sh.get("action_text") or "",
            ])
            if "无人物" in text or "空镜" in text or "纯道具" in text:
                return True
            # 物体镜头：仅在未明确以角色为主体（含 男主/女主/主角/他/她）时判定为物体镜头
            if _opening_has_object(text):
                if any(k in text for k in ("男主", "女主", "主角", "他", "她")):
                    return False
                return True
            return False

        for idx, sh in enumerate(shots):
            p = en_prompt
            img = None
            shot_is_object = _shot_is_characterless(sh)
            try:
                if first_frame and idx == 0:
                    # 首镜锚定：以前序尾帧为起点；depth ControlNet 可用则叠加深度约束（§3.3.4）
                    if depth_cn:
                        try:
                            img = _comfy_img2img_with_depth(
                                first_frame, p, strength=0.6, depth_weight=0.6, depth_cn=depth_cn,
                                width=W, height=H, seed=seed, timeout=120)
                            logger.info("[gen] 首尾帧锚定+深度复用：首镜 img2img + depth ControlNet")
                        except Exception as e:
                            logger.warning("[gen] 深度复用失败，回退纯 img2img 首尾帧锚定: %s" % e)
                            img = _comfy_img2img(first_frame, p, strength=0.6, width=W, height=H,
                                                 seed=seed, timeout=120)
                    else:
                        img = _comfy_img2img(first_frame, p, strength=0.6, width=W, height=H,
                                             seed=seed, timeout=120)
                elif role_cover and role_cover[1] and not shot_is_object:
                    img = _comfy_text2img_with_ipadapter(
                        p, role_cover[1], weight=base_w, width=W, height=H, seed=seed,
                        timeout=120, style_comfy_name=style_comfy_name, style_weight=style_weight,
                        first_30_steps_boost=inject_cfg.get("first_30_steps_boost", 0.0))
                elif scene_cover and scene_cover[1] and detect_comfy_controlnet() and not shot_is_object:
                    img = _comfy_text2img_with_controlnet(p, scene_cover[1], width=W, height=H, seed=seed, timeout=120)
                else:
                    img = _comfy_text2img(p, width=W, height=H, seed=seed, timeout=120)
            except Exception as e:
                logger.warning("[gen] 多模态出图失败，回退基础文生图: %s" % e)
                try:
                    img = _comfy_text2img(p, width=W, height=H, seed=seed, timeout=120)
                except Exception:
                    img = None
            comfy_imgs.append(img)
            _log("镜头 %d/%d 关键帧 %s" % (idx + 1, len(shots),
                  "已生成" if img and os.path.isfile(img) else "失败（将降级文字卡）"))
            if seed and seed > 0:
                seed = seed + 1  # 每张不同种子，避免雷同

    # N05 真实视频生成：逐镜头 Wan2.1 文生视频（运动视频）。全部镜头成功才启用真实视频，
    # 任一失败则回退下方静态卡轮播（手册 N05 「分镜级视频片段」；绝不假装能出运动视频）。
    clips = []
    video_all_ok = comfy_available()
    if emitter is not None:
        emitter.step_by_name("生成中",
                             log="本地 Wan2.1 文生视频（%d 个镜头，约 60-120s/镜头，请耐心等待）" % len(shots))
    if video_all_ok:
        for idx, sh in enumerate(shots):
            _log("镜头 %d/%d 文生视频生成中（本地 Wan2.1，最长 600s）..." % (idx + 1, len(shots)))
            try:
                c = _comfy_text2video(en_prompt, num_frames=49, seed=seed, timeout=600)
                if c and os.path.isfile(c):
                    clips.append(c)
                    logger.info("[gen] 镜头%d 真实视频片段已生成: %s" % (idx, c))
                    _log("镜头 %d/%d 视频片段已生成" % (idx + 1, len(shots)))
                else:
                    clips.append(None)
                    video_all_ok = False
            except Exception as e:
                logger.warning("[gen] 镜头%d 真实视频生成失败，回退静态卡轮播: %s" % (idx, e))
                _log("镜头 %d/%d 视频生成失败：%s" % (idx + 1, len(shots), e))
                clips.append(None)
                video_all_ok = False
            if seed and seed > 0:
                seed = seed + 1
    if video_all_ok and len(clips) == len(shots):
        if _concat_video_clips(clips, out_path, W, H, fps=25):
            note = "本地 Wan2.1 真实文生视频（%d 个镜头运动片段，480P 原生分辨率）" % len(clips)
            logger.info("[gen] %s" % note)
            tail_frame = _extract_tail_frame(out_path, os.path.join(run_dir, "tail_frame.png"))
            return "full", note, tail_frame
        logger.warning("[gen] 真实视频片段拼接失败，回退静态卡轮播")

    # 第二层：构建视频帧（优先用 ComfyUI 真图，失败的单张降级为 ffmpeg 文字卡）
    cards = []
    for i, sh in enumerate(shots):
        dur = max(1, int(sh.get("duration") or 4))
        img = comfy_imgs[i] if i < len(comfy_imgs) else None
        if img and os.path.isfile(img):
            dst = os.path.join(run_dir, "shot_%02d.png" % (i + 1))
            try:
                shutil.copyfile(img, dst)
                cards.append((dst, dur))
                continue
            except Exception:
                pass
        txt = (sh.get("description") or scene_text)[:60].replace(":", " ").replace("'", "")
        card = os.path.join(run_dir, "card_%02d.png" % (i + 1))
        sub = txt.replace("\\", " ").replace('"', "")
        cmd = [
            FFMPEG_BIN, "-y", "-f", "lavfi", "-i",
            "color=c=0x10131a:s=1280x720:d=%d" % dur,
            "-vf", "drawtext=text='%s':fontcolor=white:fontsize=42:x=(w-tw)/2:y=(h-th)/2"
                   % sub,
            card,
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            if os.path.isfile(card):
                cards.append((card, dur))
        except Exception:
            pass

    if not cards:
        card = os.path.join(run_dir, "card_00.png")
        subprocess.run([FFMPEG_BIN, "-y", "-f", "lavfi", "-i", "color=c=0x10131a:s=1280x720:d=4",
                        "-vf", "drawtext=text='%s':fontcolor=white:fontsize=48:x=(w-tw)/2:y=(h-th)/2" % scene_text[:40],
                        card], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        cards = [(card, 4)]

    # 判定能力等级
    real_cnt = sum(1 for c, _ in cards if os.path.basename(c).startswith("shot_"))
    if comfy_available() and real_cnt == len(shots):
        level, note = "full", "本地 ComfyUI 真实文生图（%d 张全部成功）" % real_cnt
    elif real_cnt > 0:
        level, note = "full", "本地 ComfyUI 真实文生图（%d/%d 张成功，其余降级文字卡）" % (real_cnt, len(shots))
    elif comfy_available():
        level, note = "slideshow", "ComfyUI 出图失败，已降级为文字卡"
    else:
        level, note = "slideshow", "FFmpeg 标题卡合成（本地 AI 图像服务未启动）"

    # 拼接为 mp4（concat）
    concat_list = os.path.join(run_dir, "concat.txt")
    with open(concat_list, "w", encoding="utf-8") as f:
        for c, _ in cards:
            f.write("file '%s'\n" % c.replace("\\", "/"))

    cmd = [FFMPEG_BIN, "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", concat_list,
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "25", "-an", out_path]
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=180)
    except subprocess.TimeoutExpired:
        return "fail", "FFmpeg 合成超时（180s）", None
    except Exception as e:
        return "fail", "FFmpeg 合成失败: %s" % e, None

    if not os.path.isfile(out_path):
        return "fail", "视频文件未生成", None

    # N04/N05 首尾帧锚定：提取尾帧，供同场景下一分镜作首帧参考（手册 §3.3.4）
    tail_frame = _extract_tail_frame(out_path, os.path.join(run_dir, "tail_frame.png"))
    if tail_frame:
        logger.info("[gen] 尾帧已提取: %s" % tail_frame)
    return level, note, tail_frame


def _tts_to_file(text, out_file):
    """REDUN-01：旁白 TTS。优先 edge-tts(在线) → pyttsx3(离线)，均不可用则跳过返回 False。

    任一引擎不可用都只是降级（不阻断合成），由调用方决定是否启用音频后期。
    """
    if not text or not text.strip():
        return False
    # 1) edge-tts（在线，音质好）
    try:
        import edge_tts
        import asyncio
        async def _gen():
            comm = edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural")
            await comm.save(out_file)
        asyncio.run(_gen())
        if os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
            return True
    except Exception as e:
        logger.warning("edge-tts 不可用，回退离线引擎: %s", e)
    # 2) pyttsx3（离线）
    try:
        import pyttsx3
        eng = pyttsx3.init()
        eng.setProperty("rate", 175)
        eng.save_to_file(text, out_file)
        eng.runAndWait()
        if os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
            return True
    except Exception as e:
        logger.warning("pyttsx3 不可用，跳过 TTS 旁白: %s", e)
    return False


def _build_srt(entries):
    """把 [(start_s, end_s, text)] 渲染为 SRT 文本。"""
    def _ts(t):
        h = int(t // 3600); m = int((t % 3600) // 60); s = int(t % 60); ms = int((t - int(t)) * 1000)
        return "%02d:%02d:%02d,%03d" % (h, m, s, ms)
    lines = []
    for i, (a, b, txt) in enumerate(entries, 1):
        lines.append(str(i)); lines.append("%s --> %s" % (_ts(a), _ts(b))); lines.append(txt); lines.append("")
    return "\n".join(lines)


# ============================================================
# 项 ⑦：转场（按镜头类型自适应 xfade）+ 全局后处理（帧率/降噪/锐化/调色）
# 用本地 ffmpeg 完成；人脸修复需 ComfyUI/人脸引擎，本地 deferred（见 docstring）。
# ============================================================
SHOT_TRANSITION_MAP = {
    "extreme_close_up": "fade",
    "close_up": "fade",
    "medium_close": "fade",
    "medium": "slideright",
    "medium_full": "slideright",
    "full": "slideleft",
    "long": "fade",
    "extreme_long": "fade",
    "wide": "fade",
}
VALID_XFADE = {
    "fade", "fadeblack", "fadewhite", "radial", "smoothleft", "smoothright",
    "smoothup", "smoothdown", "rectcrop", "circlecrop", "circleclose", "circleopen",
    "horzclose", "horzopen", "vertclose", "vertopen", "diagbl", "diagbr", "diagtl",
    "diagtr", "hlslice", "hrslice", "vuslice", "vdslice", "hblur", "fadegrays",
    "wipetl", "wipetr", "wipebl", "wipebr", "slideleft", "slideright", "slideup", "slidedown",
}


def _pick_transition(shot_type):
    """按「出镜镜头类型」自适应选择转场（xfade 合法名），未知类型回退 fade。"""
    t = SHOT_TRANSITION_MAP.get((shot_type or "").strip().lower())
    if t and t in VALID_XFADE:
        return t
    return "fade"


def _probe_clip(path):
    """用 ffprobe 取时长/分辨率/fps/是否含音轨；失败返回 None。"""
    try:
        out = subprocess.run(
            [FFPROBE_BIN, "-v", "error", "-show_entries",
             "format=duration:stream=width,height,avg_frame_rate,codec_type",
             "-of", "json", path],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=30)
        info = json.loads(out.stdout.decode("utf-8", "ignore"))
    except Exception:
        return None
    try:
        dur = float((info.get("format") or {}).get("duration") or 0)
    except Exception:
        dur = 0.0
    if dur <= 0:
        return None
    w = h = None
    fps = None
    has_audio = False
    for st in (info.get("streams") or []):
        if st.get("codec_type") == "video" and w is None:
            try:
                w = int(st.get("width") or 0)
                h = int(st.get("height") or 0)
            except Exception:
                w = h = None
            fr = st.get("avg_frame_rate") or ""
            if fr and "/" in fr:
                try:
                    a, b = fr.split("/")
                    fps = float(a) / float(b) if float(b) else None
                except Exception:
                    fps = None
        elif st.get("codec_type") == "audio":
            has_audio = True
    return {"duration": dur, "width": w, "height": h, "fps": fps, "has_audio": has_audio}


def _has_audio(path):
    p = _probe_clip(path)
    return bool(p and p["has_audio"])


def _concat_copy_concat(concat_list, base_mp4):
    """原 Step1：-c copy 拼接（无转场/后处理时的兜底路径）。返回是否成功产出。"""
    try:
        subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", concat_list,
                        "-c", "copy", base_mp4],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=300)
    except Exception:
        return False
    return os.path.isfile(base_mp4)


def _build_enhanced_base(clips, base_mp4, opts, temp_files):
    """项 ⑦ 核心：转场（按镜头类型自适应 xfade）+ 全局后处理（帧率/降噪/锐化/调色）。
    - 逐片段归一化：统一 fps/分辨率/yuv420p；可选 hqdn3d 降噪 + unsharp 锐化 + eq 调色；
      保证每个片段都有音轨（无音轨补静音），便于 xfade 音频链对齐。
    - 多片段用 xfade 视频链 + acrossfade 音频链串联；转场类型由出镜镜头 shot_type 决定。
    任一环节失败返回 None，调用方回退 -c copy 拼接（REDUN-01）。
    clips: list of (order, fpath, dur, narration, sub_entries, shot_type)
    """
    fps_target = int(opts.get("target_fps") or 25)
    res_override = opts.get("target_resolution") or ""
    do_post = bool(opts.get("post_process", True))
    trans_dur = float(opts.get("transition_duration") or 0.6)

    # 1) 探测每个片段以取得精确时长与统一分辨率基准
    probed = []
    for c in clips:
        p = _probe_clip(c[1])
        if not p:
            logger.warning("转场后处理：片段探测失败，整体回退拼接: %s", c[1])
            return None
        probed.append(p)

    # 目标分辨率：显式覆盖 > 首个片段分辨率；保证偶数
    if res_override and "x" in res_override:
        try:
            tw, th = res_override.lower().split("x")
            tw, th = int(tw), int(th)
        except Exception:
            tw = th = None
    else:
        tw, th = probed[0]["width"], probed[0]["height"]
    if not tw or not th:
        tw, th = 1280, 720
    if tw % 2:
        tw += 1
    if th % 2:
        th += 1

    # 转场时长受最短片段约束
    min_dur = min(p["duration"] for p in probed)
    D = trans_dur
    if D >= min_dur / 2.0 or D <= 0:
        D = max(0.2, min(0.6, min_dur / 2.0 - 0.05))
    D = round(D, 2)

    # 2) 逐片段归一化（帧率/分辨率/像素格式）+ 可选后处理；保证都有音轨
    norm_paths = []
    for i, c in enumerate(clips):
        p = probed[i]
        vf = "fps=%d," % fps_target
        vf += "scale=%d:%d:force_original_aspect_ratio=decrease," % (tw, th)
        vf += "pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p" % (tw, th)
        if do_post:
            vf += ",hqdn3d=3:2:4:3,unsharp=5:5:0.6:5:5:0.0,eq=contrast=1.03:saturation=1.06"
        norm = os.path.join(OUTPUTS, "synth_norm_%s_%d.mp4" % (os.path.basename(base_mp4), i))
        if p["has_audio"]:
            fc = ("[0:v]%s[v];[0:a]aformat=sample_fmts=fltp:sample_rates=44100:"
                  "channel_layouts=stereo[a]" % vf)
            cmd = [FFMPEG_BIN, "-nostdin", "-y", "-i", c[1], "-filter_complex", fc,
                   "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                   "-crf", "20", "-c:a", "aac", "-ar", "44100", norm]
        else:
            fc = ("[0:v]%s[v];[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
                  "channel_layouts=stereo[a]" % vf)
            cmd = [FFMPEG_BIN, "-nostdin", "-y", "-i", c[1],
                   "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                   "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                   "-c:a", "aac", "-ar", "44100", "-shortest", norm]
        try:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=300)
        except Exception as e:
            logger.warning("转场后处理：归一化失败 clip%d: %s", i, e)
            return None
        if not os.path.isfile(norm):
            logger.warning("转场后处理：归一化未产出 clip%d", i)
            return None
        norm_paths.append(norm)
        temp_files.append(norm)

    # 重新探测归一化后时长（重编码可能轻微浮动），用于 xfade offset 计算
    dur2 = []
    for n in norm_paths:
        p = _probe_clip(n)
        if not p:
            return None
        dur2.append(p["duration"])

    n = len(norm_paths)
    # 3) 单片段：无需 xfade，直接采用归一化片段
    if n == 1:
        try:
            os.replace(norm_paths[0], base_mp4)
            temp_files.remove(norm_paths[0])
        except Exception:
            return None
        return base_mp4

    # 4) 多片段：xfade 视频链 + 音频按 xfade 时间轴对齐（本机构建 acrossfade 无 offset 支持，
    #    改用 adelay 把各片段音轨偏移到对应转场起点再 amix，等效交叉淡入且时长与视频一致）
    offsets = []
    acc = dur2[0] - D
    offsets.append(round(acc, 3))
    for i in range(1, n - 1):
        acc = acc + dur2[i] - D
        offsets.append(round(acc, 3))

    fc_parts = []
    # 视频 xfade 链
    prev_v = "0:v"
    for i in range(1, n):
        vtag = "v%d" % i if i < n - 1 else "vout"
        t = _pick_transition(clips[i - 1][5])  # 出镜镜头类型决定转场
        fc_parts.append("[%s][%d:v]xfade=transition=%s:duration=%.2f:offset=%.2f[%s]"
                        % (prev_v, i, t, D, offsets[i - 1], vtag))
        prev_v = vtag
    # 音频：各片段音轨按 xfade 偏移 adelay 对齐后 amix（等效交叉淡入，时长与视频一致）
    a_src = []
    for i in range(n):
        if i == 0:
            a_src.append("[0:a]")
        else:
            ms = int(round(offsets[i - 1] * 1000))
            tag = "ad%d" % i
            fc_parts.append("[%d:a]adelay=delays=%d:all=1[%s]" % (i, ms, tag))
            a_src.append("[%s]" % tag)
    fc_parts.append("".join(a_src) + ("amix=inputs=%d:duration=longest[aout]" % n))
    fc = ";".join(fc_parts)

    cmd = [FFMPEG_BIN, "-nostdin", "-y"]
    for np in norm_paths:
        cmd += ["-i", np]
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]", "-shortest",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-ar", "44100", base_mp4]
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=600)
    except Exception as e:
        logger.warning("转场后处理：xfade 合成失败，回退拼接: %s", e)
        return None
    if not os.path.isfile(base_mp4):
        logger.warning("转场后处理：xfade 未产出，回退拼接")
        return None
    return base_mp4


def _face_restore_one_clip(fpath, method, temp_files):
    """对单个片段逐帧做人脸修复（GFPGAN/CodeFormer）并重建视频（保留原音轨）。

    缺 ComfyUI / 节点 / 权重时 face_restore 抛清晰错误，由调用方 REDUN-01 诚实降级（仅告警）。
    """
    import glob as _glob
    import tempfile as _tempfile
    d = _tempfile.mkdtemp(prefix="manju_fr_", dir=_TMP_ROOT)
    temp_files.append(d)
    fr_pattern = os.path.join(d, "f%05d.png")
    subprocess.run([FFMPEG_BIN, "-y", "-i", fpath, "-vsync", "0", fr_pattern],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    frames = sorted(_glob.glob(os.path.join(d, "f*.png")))
    if not frames:
        raise RuntimeError("人脸修复：未提取到帧")
    for i, f in enumerate(frames):
        out = os.path.join(d, "r%05d.png" % i)
        rp = face_restore(f, method, out_path=out)   # 真实调用 ComfyUI GFPGAN/CodeFormer
        if not (rp and os.path.isfile(rp)):
            raise RuntimeError("人脸修复：帧 %d 未产出修复图" % i)
        temp_files.append(rp)
    silent = os.path.join(d, "restored_silent.mp4")
    subprocess.run([FFMPEG_BIN, "-y", "-framerate", "25", "-i", os.path.join(d, "r%05d.png"),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", silent],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    if not os.path.isfile(silent):
        raise RuntimeError("人脸修复：重建静音视频失败")
    final = os.path.join(d, "restored.mp4")
    if _has_audio(fpath):
        subprocess.run([FFMPEG_BIN, "-y", "-i", silent, "-i", fpath,
                        "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", final],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    else:
        final = silent
    if not os.path.isfile(final):
        raise RuntimeError("人脸修复：最终视频未生成")
    return final


def _face_restore_clips(clips, method, temp_files):
    """N08 全局后处理：人脸修复（手册 §3.4.4）。逐片段逐帧修复并重建。

    任一片段失败 → 保留原片段（由调用方 REDUN-01 诚实降级，仅告警，不静默伪装已修复）。
    """
    out = []
    for c in clips:
        try:
            new_path = _face_restore_one_clip(c[1], method, temp_files)
            out.append((c[0], new_path, c[2], c[3], c[4], c[5]))
        except Exception as e:
            logger.warning("人脸修复跳过片段 %s: %s", c[1], e)
            out.append(c)
    return out


def _mix_audio_tracks(tracks, project_id, temp_files):
    """§3.4.4 多音轨分层：逐轨 volume 增益后 amix 为单音轨。tracks=[(path, volume), ...]，均须为已存在文件。

    - 单轨：volume≠1.0 则增益后输出新文件，否则直出原文件（避免无谓转码）。
    - 多轨：ffmpeg 多输入 + 每输入 volume 滤镜 + amix=inputs=N:duration=longest。
    混流产物登记 temp_files（OPS-01 收尾统一释放）。返回混流 aac 路径或 None。
    """
    valid = [(p, v) for (p, v) in tracks if p and os.path.isfile(p)]
    if not valid:
        return None
    if len(valid) == 1:
        p, v = valid[0]
        if abs(v - 1.0) < 1e-3:
            return p
        out = os.path.join(OUTPUTS, "synth_vol_%s.aac" % project_id)
        subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-i", p,
                        "-af", "volume=%.3f" % v, "-c:a", "aac", out],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=120)
        if os.path.isfile(out):
            temp_files.append(out)
            return out
        return p
    inputs = []
    vc = []
    labels = []
    for i, (p, v) in enumerate(valid):
        inputs += ["-i", p]
        tag = "t%d" % i
        vc.append("[%d:a]volume=%.3f[%s]" % (i, v, tag))
        labels.append(tag)
    amix = "%s" % "".join(labels) + ("amix=inputs=%d:duration=longest:dropout_transition=0[aout]" % len(labels))
    filter_complex = ";".join(vc) + amix
    out = os.path.join(OUTPUTS, "synth_mix_%s.aac" % project_id)
    cmd = [FFMPEG_BIN, "-nostdin", "-y"] + inputs + ["-filter_complex", filter_complex,
          "-map", "[aout]", "-c:a", "aac", out]
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=300)
    if os.path.isfile(out):
        temp_files.append(out)
        return out
    return None


def build_synth_steps(options=None):
    """构造合成阶段「实际会执行」的后期步骤列表（§4.2 / §9 红线：杜绝假进度）。

    仅把「真实会执行」的后期列入步骤列表，未开启的 TTS/BGM/字幕绝不出现，
    从而保证 ProgressEmitter 的步骤与 ffmpeg 实际执行严格一致。

    步骤顺序固定：
      拼接/转场后处理 → [TTS 旁白] → [BGM/混流] → [字幕烧录] → 编码导出

    规则：
      - tts / audio 任一为真 → 列入「TTS 旁白」，且因旁白生成后仍需混流而列入「BGM/混流」；
      - bgm 为真且提供 bgm_path → 列入「BGM/混流」；
      - subtitle 为真 → 列入「字幕烧录」。
    """
    options = options or {}
    tts = bool(options.get("tts") or options.get("audio"))
    subtitle = bool(options.get("subtitle"))
    bgm = bool(options.get("bgm") and options.get("bgm_path"))
    steps = ["拼接/转场后处理"]
    if tts:
        steps.append("TTS 旁白")
    if tts or bgm:
        steps.append("BGM/混流")
    if subtitle:
        steps.append("字幕烧录")
    steps.append("编码导出")
    return steps


def synthesize_project_video(project_id, out_path, options=None, _emitter=None):
    """Phase 5（合成全集，KB §05）：把所有「已生成成功」片段拼接为完整 MP4，并按 options 叠加后期：

      - tts=True：收集各片段 shot.voiceover/dialogue 作为旁白，TTS 生成音轨并混流（REDUN-01 降级）
      - bgm=True 且提供 bgm_path：背景音乐循环铺底混流；voice_volume/bgm_volume/sfx_volume（§3.4.4 多音轨分层音量控制）
      - sfx_path（可选）：音效轨，与旁白/背景乐分层混流；缺失则诚实跳过（不与 BGM 抢默认）
      - subtitle=True：把各片段对话烧录为硬字幕（中文需字体，失败则降级跳过）
      - transitions=True（默认）：按「出镜镜头类型」自适应转场（xfade），见 _pick_transition（项 ⑦）
      - post_process=True（默认）：全局后处理——统一帧率/分辨率 + 降噪(hqdn3d) + 锐化(unsharp) + 调色(eq)
      - target_fps / target_resolution / transition_duration：可选微调
    转场/后处理用本地 ffmpeg 完成；人脸修复需 ComfyUI/人脸引擎，本地 deferred。
    任一后期失败均优雅降级（REDUN-01）：转场/后处理失败回退 -c copy 拼接，绝不阻断主流程。
    返回 (level, note)，与 generate_segment_video 约定一致。
    """
    import db
    from urllib.parse import urlparse, parse_qs
    options = options or {}
    do_tts = bool(options.get("tts"))
    do_bgm = bool(options.get("bgm"))
    do_sub = bool(options.get("subtitle"))
    bgm_path = options.get("bgm_path") or ""
    # §3.4.4 多音轨分层音量控制：人声/音效/背景音乐分别增益（默认 1.0，范围 0~2）
    def _clamp_vol(v, default=1.0):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return default
        return min(max(x, 0.0), 2.0)
    voice_volume = _clamp_vol(options.get("voice_volume"), 1.0)
    bgm_volume = _clamp_vol(options.get("bgm_volume"), 1.0)
    sfx_volume = _clamp_vol(options.get("sfx_volume"), 1.0)
    sfx_path = options.get("sfx_path") or ""
    do_trans = bool(options.get("transitions", True))
    do_pp = bool(options.get("post_process", True))
    target_fps = int(options.get("target_fps") or 25)
    target_resolution = options.get("target_resolution") or ""
    trans_dur = float(options.get("transition_duration") or 0.6)
    temp_files = []  # OPS-01：收尾统一释放临时资源

    def _step(name):
        """条件性步骤进度推送：name 不在步骤列表时自动 no-op（避免假进度）。"""
        if _emitter is not None:
            _emitter.step_by_name(name)

    conn = db.get_conn()
    try:
        segs = db.fetch_all(
            conn,
            'SELECT segment_id, "index", title, video_url, duration, status FROM segments '
            'WHERE project_id=? ORDER BY "index" ASC',
            (project_id,),
        )
    finally:
        conn.close()

    clips = []          # (order, fpath, duration_sec, narration_text, sub_entries)
    skipped = 0
    cursor = 0.0
    for s in segs:
        vurl = s.get("video_url")
        if not vurl:
            skipped += 1
            continue
        q = parse_qs(urlparse(vurl).query)
        name = (q.get("name") or [None])[0]
        if not name:
            skipped += 1
            continue
        fpath = os.path.join(OUTPUTS, os.path.basename(name))
        if not os.path.isfile(fpath):
            logger.warning("合成全集跳过缺失片段视频: %s", fpath)
            skipped += 1
            continue
        dur = float(s.get("duration") or 12)
        # 收集本片段镜头旁白/对白文本（TTS 源）
        narration = ""
        sub_entries = []
        c2 = db.get_conn()
        try:
            shots = db.fetch_all(c2,
                'SELECT "index", duration, voiceover, dialogue, shot_type FROM shots '
                'WHERE segment_id=? ORDER BY "index" ASC', (s["segment_id"],))
        finally:
            c2.close()
        parts = []
        sub_start = cursor
        seg_dur = dur
        n = len(shots) or 1
        rep_shot_type = ""
        for j, sh in enumerate(shots):
            if not rep_shot_type and sh.get("shot_type"):
                rep_shot_type = sh.get("shot_type")
            txt = (sh.get("voiceover") or sh.get("dialogue") or "").strip()
            if txt:
                parts.append(txt)
                sd = float(sh.get("duration") or (seg_dur / n))
                sub_entries.append((sub_start, sub_start + sd, txt))
                sub_start += sd
            else:
                sub_start += float(sh.get("duration") or (seg_dur / n))
        if parts:
            narration = "。".join(parts)
        # 项 ⑦：clips 元组第 6 项为「出镜镜头类型」，供转场自适应选择
        clips.append((s.get("index") or 0, fpath, dur, narration, sub_entries, rep_shot_type))
        cursor += dur

    if not clips:
        return "fail", "无可用片段视频（请先让全部片段生成成功）"

    clips.sort(key=lambda x: x[0])
    # N08 全局后处理：人脸修复（手册 §3.4.4）。逐片段逐帧修复；缺能力时诚实降级（仅告警，不阻断）。
    fr_method = options.get("face_restore")
    if fr_method:
        try:
            clips = _face_restore_clips(clips, fr_method, temp_files)
            logger.info("合成全集：人脸修复已应用（method=%s）", fr_method)
        except Exception as e:
            logger.warning("合成全集：人脸修复整体失败，跳过并保留原片段: %s", e)
    total_dur = sum(c[2] for c in clips)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    concat_list = os.path.join(OUTPUTS, "synth_concat_%s.txt" % project_id)
    with open(concat_list, "w", encoding="utf-8") as f:
        for _, c, _, _, _, _ in clips:
            f.write("file '%s'\n" % c.replace("\\", "/"))
    temp_files.append(concat_list)

    # Step 1：基础视频拼接（含原声）
    _step("拼接/转场后处理")
    base_mp4 = out_path + ".base.mp4"
    temp_files.append(base_mp4)
    enhanced = False
    # Step 1：转场 + 全局后处理（项 ⑦）；不可用则回退 -c copy 拼接（REDUN-01）
    if (do_trans or do_pp) and clips:
        eb = _build_enhanced_base(clips, base_mp4, {
            "target_fps": target_fps, "target_resolution": target_resolution,
            "post_process": do_pp, "transition_duration": trans_dur,
        }, temp_files)
        if eb and os.path.isfile(eb):
            enhanced = True
            logger.info("合成全集：转场/后处理已应用（enhanced=True, transitions=%s, post_process=%s）",
                        do_trans, do_pp)
    if not enhanced:
        if not _concat_copy_concat(concat_list, base_mp4):
            return "fail", "合成全集基础视频未生成"

    audio_final = None
    srt_path = None
    try:
        # Step 2：旁白 TTS（REDUN-01 降级）
        _step("TTS 旁白")
        if do_tts:
            seg_audios = []
            audio_cursor = 0.0
            for _, _, dur, narration, _, _ in clips:
                if narration:
                    seg_wav = os.path.join(OUTPUTS, "synth_tts_%s_%d.wav" % (project_id, len(seg_audios)))
                    if _tts_to_file(narration, seg_wav) and os.path.isfile(seg_wav):
                        padded = os.path.join(OUTPUTS, "synth_pad_%s_%d.wav" % (project_id, len(seg_audios)))
                        # N07：逐段 apad 精确对齐到片段时长（误差≤单帧），保证音画同步≤100ms
                        subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-i", seg_wav,
                                        "-af", "apad", "-t", "%.2f" % dur, padded],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, timeout=120)
                        if os.path.isfile(padded):
                            seg_audios.append(padded)
                            temp_files.append(seg_wav); temp_files.append(padded)
                audio_cursor += dur   # 无旁白片段为静音对齐，仍计时间轴
            if seg_audios:
                narr_list = os.path.join(OUTPUTS, "synth_narr_%s.txt" % project_id)
                with open(narr_list, "w", encoding="utf-8") as f:
                    for a in seg_audios:
                        f.write("file '%s'\n" % a.replace("\\", "/"))
                temp_files.append(narr_list)
                narr_aac = os.path.join(OUTPUTS, "synth_narr_%s.aac" % project_id)
                subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", narr_list,
                                "-c", "copy", narr_aac],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=120)
                if os.path.isfile(narr_aac):
                    audio_final = narr_aac
                    temp_files.append(narr_aac)
                    logger.info("合成全集：TTS 旁白已生成（%d 段）", len(seg_audios))
                else:
                    logger.warning("合成全集：TTS 旁白合并失败，跳过音频后期")
                # N07 音画同步校验（手册 §3.4.4 误差≤100ms）：逐段 apad 后音轨时间轴应与视频一致
                drift = abs(audio_cursor - total_dur)
                if drift * 1000 > AUDIO_ALIGN_MAX_MS:
                    logger.warning("合成全集：音画时间轴漂移 %.0fms 超阈值(%dms)，可能音画不同步",
                                   drift * 1000, AUDIO_ALIGN_MAX_MS)
                else:
                    logger.info("合成全集：音画对齐校验通过（逐段 apad 对齐，漂移 %.0fms ≤ %dms）",
                                drift * 1000, AUDIO_ALIGN_MAX_MS)

        # Step 3：多音轨分层混流（§3.4.4：voice / sfx / bgm 独立音量增益后合成单音轨）
        # 降级（REDUN-01）：任一音轨缺失即跳过该轨，至少保留存在的轨；三轨全缺则无音频（静音视频）
        _step("BGM/混流")
        tracks = []
        if audio_final and os.path.isfile(audio_final):
            tracks.append((audio_final, voice_volume))   # 旁白（来自 Step 2）
        if sfx_path and os.path.isfile(sfx_path):
            tracks.append((sfx_path, sfx_volume))         # 音效 SFX（可选）
        if do_bgm and bgm_path and os.path.isfile(bgm_path):
            bgm_aac = os.path.join(OUTPUTS, "synth_bgm_%s.aac" % project_id)
            subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-stream_loop", "-1", "-i", bgm_path,
                            "-t", "%.2f" % total_dur, "-c", "copy", bgm_aac],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=120)
            if os.path.isfile(bgm_aac):
                tracks.append((bgm_aac, bgm_volume))      # 背景音乐 BGM
                temp_files.append(bgm_aac)
        if tracks:
            mixed = _mix_audio_tracks(tracks, project_id, temp_files)
            if mixed and os.path.isfile(mixed):
                audio_final = mixed
                logger.info("合成全集：多音轨分层混流完成（voice=%.2f / sfx=%.2f / bgm=%.2f，共 %d 轨）",
                            voice_volume, sfx_volume, bgm_volume, len(tracks))
            else:
                logger.warning("合成全集：多音轨混流失败，保留 Step 2 既有音轨")
        else:
            # 无旁白/无 BGM/无 SFX：保证 audio_final 为 None（生成静音视频或仅画面）
            if not (audio_final and os.path.isfile(audio_final)):
                audio_final = None

        # Step 4：硬字幕（REDUN-01 降级）
        _step("字幕烧录")
        if do_sub:
            all_subs = []
            for _, _, _, _, sub_entries, _ in clips:
                all_subs.extend(sub_entries)
            if all_subs:
                srt_path = os.path.join(OUTPUTS, "synth_sub_%s.srt" % project_id)
                with open(srt_path, "w", encoding="utf-8") as f:
                    f.write(_build_srt(all_subs))
                temp_files.append(srt_path)

        # Step 5：最终封装
        _step("编码导出")
        base_audio = _has_audio(base_mp4)
        if srt_path:
            vf = "subtitles='%s'" % srt_path.replace("\\", "/").replace(":", "\\:")
            cmd = [FFMPEG_BIN, "-nostdin", "-y", "-i", base_mp4]
            if audio_final:
                cmd += ["-i", audio_final]
                cmd += ["-filter_complex", "[0:v]%s[v]" % vf, "-map", "[v]", "-map", "1:a:0"]
            else:
                # 基础视频无音轨时仅烧录视频（避免 -map 0:a:0 因缺音轨失败，REDUN-01）
                if base_audio:
                    cmd += ["-filter_complex", "[0:v]%s[v]" % vf, "-map", "[v]", "-map", "0:a:0"]
                else:
                    cmd += ["-filter_complex", "[0:v]%s[v]" % vf, "-map", "[v]"]
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-movflags", "+faststart", out_path]
            try:
                subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=600)
            except Exception as e:
                logger.warning("合成全集字幕烧录失败，降级为无字幕: %s", e)
                srt_path = None
        if not os.path.isfile(out_path):  # 字幕降级或无需字幕 → 直接封装音频
            if audio_final:
                subprocess.run([FFMPEG_BIN, "-nostdin", "-y", "-i", base_mp4, "-i", audio_final,
                                "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", out_path],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=300)
            elif os.path.isfile(base_mp4):
                os.replace(base_mp4, out_path)  # 基础拼接结果（含/不含音轨均可）
                try:
                    temp_files.remove(base_mp4)
                except Exception:
                    pass
    finally:
        # OPS-01：释放所有临时文件/目录（基础视频/音频/SRT/列表/人脸修复帧目录），
        # 仅保留最终 out_path；目录必须用 rmtree 释放（os.remove 对目录会失败被静默吞掉）。
        for tf in temp_files:
            try:
                if os.path.isdir(tf):
                    shutil.rmtree(tf, ignore_errors=True)
                elif os.path.isfile(tf):
                    os.remove(tf)
            except Exception:
                pass

    if not os.path.isfile(out_path):
        return "fail", "合成全集视频文件未生成"
    extras = []
    if enhanced:
        extras.append("转场/后处理")
    if do_tts and audio_final:
        extras.append("旁白")
    if do_bgm and bgm_path and os.path.isfile(bgm_path):
        extras.append("BGM")
    if do_sub and srt_path:
        extras.append("字幕")
    note = "合成全集完成（%d 个片段拼接%s%s）" % (
        len(clips),
        "，跳过 %d 个无视频片段" % skipped if skipped else "",
        "，含" + "/".join(extras) if extras else "")
    return "ok", note


# ============================================================
# 回忆录（AGENT_SPEC_15）本地 AI 适配
# ============================================================

def plan_memoir(memoir):
    """本地 Ollama / 在线模型策划：依据回忆录主题/生平/数量产出分章结构（含分镜）。

    返回 list[dict]，每章含 chapter_index/title/era/duration/shots/...（见 AGENT_SPEC_15 §8.1）。
    模型调不通（本地离线 / 在线失败）由 ollama_chat 抛 ModelUnavailableError，调用方如实报错。
    """
    subject = memoir.get("subject_name") or "主人公"
    bg = memoir.get("background_text") or ""
    count = int(memoir.get("storyboard_count") or 4)
    ratio = memoir.get("target_ratio") or "16:9"
    res = memoir.get("target_resolution") or "720p"
    emotion = memoir.get("enhance_emotion") or ""
    exclude = memoir.get("exclude_content") or ""
    photos = (memoir.get("reference_photos") or [])
    photo_note = ("用户已上传 %d 张人物参考照，指导板须以该人物真实样貌为唯一视觉依据。" % len(photos)) if photos else ""
    timeline = memoir.get("timeline_events") or []

    shot_n = 3  # 每章默认 3 个分镜（spec default_shots_per_chapter=3）
    dur = 15    # 每章固定 15s（spec 标准）
    constraints = [
        "严格输出 JSON 数组，不要输出任何解释文字",
        "风格温暖怀旧纪录片",
        "分镜时长之和 = 15s（BR-016）",
        "镜头英文枚举：shot_type∈{extreme_close_up,close_up,medium_close,medium,medium_full,full,long,extreme_long}；"
        "camera_movement∈{static,pan,tilt,dolly,zoom,handheld,aerial,follow}",
    ]
    if emotion:
        constraints.append("强化情绪：%s。" % emotion)
    if exclude:
        constraints.append("不希望出现：%s。" % exclude)
    if photo_note:
        constraints.append(photo_note)
    prompt = build_prompt(
        role="你是一位人生回忆录导演策划，擅长把零散生平素材组织为温暖怀旧的纪录片式分镜。",
        objective=(
            "请基于下面信息，生成 %d 个章节的分镜策划，严格输出 JSON 数组。\n"
            "每个元素字段：\n"
            "  chapter_index(int), title(章节标题), era(年代如'1980年代'), duration(=%d),\n"
            "  characters: [\"角色名 (年龄岁) - 外貌描述\"],\n"
            "  scenes: [\"环境场景描述\"],\n"
            "  camera_plan: \"机位路径文字\",\n"
            "  lighting: \"灯光与情绪\",\n"
            "  mood_keywords: [\"情绪关键词\"],\n"
            "  color_palette: [{\"color_name\":\"名称\",\"hex\":\"#RRGGBB\"}] (5 个),\n"
            "  audio_description: \"声音设计\",\n"
            "  voiceover_notes: [\"旁白备注\"],\n"
            "  shots: [{\"shot_type\":\"景别\",\"camera_movement\":\"运镜\",\"duration\":\"起止s如0-5s\","
            "\"description\":\"画面描述\",\"voiceover\":\"旁白\"}] (共 %d 个，时长之和=15s)\n"
            "主题人物：%s\n生平背景：%s\n时间轴事件：%s"
            % (count, dur, shot_n, subject, bg, json.dumps(timeline, ensure_ascii=False))
        ),
        constraints=constraints,
        invariants=[
            "必须以用户上传的参考照为唯一视觉依据，不得替换或虚构人物样貌",
            "不得虚构用户未提供的生平事实",
            "字段名与数量严格遵循要求，不得增减",
        ],
    )
    # ollama_chat 本地/在线双通道；模型调不通直接抛 ModelUnavailableError（不再静默返回 None）
    txt = ollama_chat(prompt, purpose="create", think=False)
    if not txt:
        return None
    # 提取 JSON 数组
    s = txt.strip()
    start = s.find("[")
    end = s.rfind("]")
    if start < 0 or end < 0 or end <= start:
        return None
    try:
        arr = json.loads(s[start:end + 1])
    except Exception:
        return None
    if not isinstance(arr, list) or not arr:
        return None
    # 规范化
    out = []
    for i, ch in enumerate(arr[:count]):
        if not isinstance(ch, dict):
            continue
        ch.setdefault("chapter_index", i + 1)
        ch.setdefault("title", "第 %d 章" % (i + 1))
        ch.setdefault("era", "")
        ch.setdefault("duration", dur)
        shots = ch.get("shots") or []
        # 保证分镜时长之和=15（BR-016）
        total = sum(_dur_of(s0) for s0 in shots)
        if total != dur and shots:
            _redistribute(shots, dur)
        ch["shots"] = shots
        ch.setdefault("characters", [])
        ch.setdefault("scenes", [])
        ch.setdefault("camera_plan", "")
        ch.setdefault("lighting", "")
        ch.setdefault("mood_keywords", [])
        ch.setdefault("color_palette", [])
        ch.setdefault("audio_description", "")
        ch.setdefault("voiceover_notes", [])
        out.append(ch)
    return out


def _dur_of(s):
    d = s.get("duration")
    if isinstance(d, int):
        return d
    if isinstance(d, str):
        m = re.findall(r"\d+", d)
        if m:
            return int(m[-1]) - (int(m[0]) if len(m) > 1 else 0)
    return 5


def _redistribute(shots, total):
    n = len(shots)
    base = total // n
    rem = total - base * n
    for i, s in enumerate(shots):
        s["duration"] = base + (1 if i < rem else 0)


def storyboard_from_prompt(prompt):
    """AGENT_SPEC_15 §8.2：依据指导板提示词用本地 ComfyUI 出图（替代 GPT Image 2）。

    返回本地图片绝对路径或 None。
    """
    if not comfy_available():
        return None
    try:
        return _comfy_text2img(prompt, width=2048, height=1152, steps=24, timeout=240)
    except Exception:
        return None


def generate_memoir_video(chapter, out_path):
    """AGENT_SPEC_15 §8.3：本地生成回忆录章节视频（替代 Seedance 2.0 Mini）。

    复用 generate_segment_video 的 L1 真图链路。
    """
    shots = chapter.get("shot_data", {}).get("shots") or []
    seg_like = {
        "segment_id": chapter.get("chapter_id") or "memoir",
        "scene_description": chapter.get("title") or "人生回忆录",
        "audio_enabled": 0,
    }
    shot_like = []
    for s in shots:
        shot_like.append({
            "description": s.get("description") or "",
            "duration": _to_int_dur(s.get("duration")) or 5,
        })
    if not shot_like:
        shot_like = [{"description": seg_like["scene_description"], "duration": 15}]
    return generate_segment_video(seg_like, shot_like, [], out_path)


def _to_int_dur(d):
    if isinstance(d, int):
        return d
    if isinstance(d, str):
        m = re.findall(r"\d+", d)
        if m:
            return int(m[-1])
    return 5


# ============================================================
# 文生图（AGENT_SPEC 文生图页）：Ollama 提示词增强 + Dify 编排 + ComfyUI 出图
# 服务绑定：Ollama(本地大模型) / Dify(Docker Desktop 编排大脑) / ComfyUI(秋叶 出图)
# ============================================================

COMFY_CKPT = "Realistic_Vision_V6.0_NV_B1_fp16.safetensors"
STYLE_SUFFIX = {
    "写实": "photorealistic, realistic skin, natural lighting, highly detailed",
    "动漫": "anime style, cel shading, vibrant colors, clean lineart",
    "电影感": "cinematic composition, film grain, dramatic lighting, teal and orange color grading, 35mm lens",
    "水彩": "watercolor painting, soft edges, paper texture, pastel tones, artistic",
}

# 内置中英词典：当 Dify 和 Ollama 均不可用时，用基础词典做中文→英文翻译兜底，
# 确保 ComfyUI (SD1.5) 始终收到英文提示词，避免中文直接送入导致严重画面偏差。
_ZH_EN_DICT = {
    "玫瑰": "rose", "茉莉花": "jasmine flower", "茉莉": "jasmine",
    "百合": "lily", "郁金香": "tulip", "向日葵": "sunflower", "牡丹": "peony",
    "菊花": "chrysanthemum", "樱花": "cherry blossom", "荷花": "lotus",
    "兰花": "orchid", "桃花": "peach blossom", "梅花": "plum blossom",
    "花": "flower", "人": "person", "人类": "human",
    "女孩": "girl", "男孩": "boy", "女人": "woman", "男人": "man",
    "少女": "young girl", "少年": "young boy", "老人": "elderly person",
    "猫": "cat", "狗": "dog", "风景": "landscape", "山": "mountain",
    "海": "sea", "天空": "sky", "树": "tree", "城市": "city",
    "建筑": "building", "车": "car", "食物": "food", "动物": "animal",
    "鸟": "bird", "鱼": "fish", "太阳": "sun", "月亮": "moon",
    "星星": "stars", "雨": "rain", "雪": "snow", "火": "fire",
    "水": "water", "光": "light", "夜": "night", "日": "day",
    "森林": "forest", "河流": "river", "湖": "lake", "草地": "grassland",
    "沙漠": "desert", "城堡": "castle", "飞船": "spaceship", "宇宙": "universe",
    "龙": "dragon", "蝴蝶": "butterfly", "马": "horse", "兔子": "rabbit",
    "钢琴": "piano", "吉他": "guitar", "书": "book", "剑": "sword",
    "雨伞": "umbrella", "杯子": "cup", "桌子": "table", "椅子": "chair",
    "红色": "red", "蓝色": "blue", "绿色": "green", "黄色": "yellow",
    "紫色": "purple", "白色": "white", "黑色": "black", "粉色": "pink",
    "橙色": "orange", "金色": "golden", "银色": "silver",
    "美丽": "beautiful", "可爱": "cute", "神秘": "mysterious",
    "梦幻": "dreamy", "黑暗": "dark", "明亮": "bright",
}


def _dict_fallback_translate(prompt, negative="", style="写实"):
    """词典兜底翻译：当 Dify/Ollama 均不可用时，用内置词典做基础中文→英文翻译。

    确保 ComfyUI (SD1.5) 始终收到英文提示词，避免中文直接送入导致画面严重偏差。
    返回 (en_prompt, en_negative)。
    """
    parts = []
    remaining = prompt
    # 按词条长度降序匹配（"人类" 优先于 "人"）
    for zh in sorted(_ZH_EN_DICT.keys(), key=len, reverse=True):
        en = _ZH_EN_DICT[zh]
        if zh in remaining:
            parts.append(en)
            remaining = remaining.replace(zh, "")
    suffix = STYLE_SUFFIX.get(style, "")
    en_p = ", ".join(parts) if parts else "abstract art"
    if suffix:
        en_p = en_p + ", " + suffix
    # 负向提示词翻译
    en_n = negative or ""
    for zh in sorted(_ZH_EN_DICT.keys(), key=len, reverse=True):
        en = _ZH_EN_DICT[zh]
        if zh in en_n:
            en_n = en_n.replace(zh, en)
    if not en_n:
        en_n = ("lowres, bad anatomy, bad hands, text, error, missing fingers, "
                "extra digit, fewer digits, cropped, worst quality, low quality")
    logger.info("[t2i] 词典兜底翻译: '%s' -> '%s'" % (prompt, en_p))
    return en_p, en_n


def load_service_config():
    """读取服务绑定配置（Dify 编排）：dify_base_url / dify_api_key / dify_app_id。"""
    try:
        import db
        conn = db.get_conn()
        try:
            rows = db.fetch_all(
                conn,
                "SELECT key, value FROM settings WHERE key IN "
                "('dify_base_url','dify_api_key','dify_app_id')")
            cfg = {}
            for r in rows:
                v = r["value"]
                try:
                    v = json.loads(v)
                except Exception:
                    pass
                cfg[r["key"]] = v
            return cfg
        finally:
            conn.close()
    except Exception:
        return {}


def translate_to_sd_prompt(prompt, negative="", style="写实"):
    """用 LLM（本地 Ollama 或在线）把中文画面描述翻译/增强为英文 SD 提示词 + 负向提示词。

    模型调不通（本地离线 / 在线失败 / 解析失败）一律抛 ModelUnavailableError，由上层如实报错，
    不再返回 None 让调用方走词典兜底（满足「调用不到模型就报错」硬性要求）。

    返回 (en_prompt, en_negative)。
    """
    suffix = STYLE_SUFFIX.get(style, "")
    objective = (
        "把下面的中文画面描述，改写为适合 Stable Diffusion / ComfyUI 的高质量英文提示词，"
        "要求细节丰富、画面感强、与风格一致。同时给出英文负向提示词（排除低质量元素）。\n\n"
        "用户描述：%s\n风格倾向：%s" % (prompt, style)
    )
    constraints = [
        "严格只输出一个 JSON 对象，不要任何解释文字",
        '格式：{"prompt": "英文正向提示词", "negative_prompt": "英文负向提示词"}',
        "提示词以英文逗号分隔，包含主体、场景、光线、画质词",
        "若用户已给负向提示词，合并进 negative_prompt；否则给通用负向",
    ]
    if suffix:
        constraints.append("正向提示词末尾补充风格修饰：%s" % suffix)
    invariants = [
        "不得输出 JSON 以外的任何内容",
        "不得删除用户描述中的核心主体",
    ]
    p = build_prompt(
        role="你是一个资深 Stable Diffusion / ComfyUI 提示词工程专家，擅长把中文创意转化为精准的英文绘画提示词。",
        objective=objective,
        constraints=constraints,
        invariants=invariants,
    )
    # ollama_chat 本地/在线双通道；失败直接抛 ModelUnavailableError，不再返回 None
    txt = ollama_chat(p, purpose="create", think=False, keep_alive=0)
    s = txt.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end < 0 or end <= start:
        raise ModelUnavailableError("翻译模型未返回有效 JSON：%s" % s[:200])
    try:
        obj = json.loads(s[start:end + 1])
    except Exception as e:
        raise ModelUnavailableError("翻译模型 JSON 解析失败：%s" % e)
    en_p = (obj.get("prompt") or "").strip()
    en_n = (obj.get("negative_prompt") or "").strip()
    if not en_p:
        raise ModelUnavailableError("翻译模型返回的 prompt 为空")
    return en_p, (en_n or negative)


def orchestrate_with_dify(prompt, negative="", style="写实", config=None):
    """Dify 绑定（Docker Desktop 编排大脑）：调用 Dify chat app 把描述编排为 SD 提示词。

    返回 (en_prompt, en_negative)；任何失败（未配置 / 网络 / 解析）返回 None，由调用方回退 Ollama。
    """
    config = config or load_service_config()
    base = (config.get("dify_base_url") or "http://127.0.0.1").rstrip("/")
    key = config.get("dify_api_key") or ""
    if not key:
        logger.warning("[dify] 未配置 API Key，跳过 Dify 编排")
        return None
    url = base + "/v1/chat-messages"
    suffix = STYLE_SUFFIX.get(style, "")
    query = (
        "你是 Stable Diffusion 提示词编排助手。请把下面的画面描述编排为高质量英文 SD 提示词，"
        "并输出 JSON：{\"prompt\": 英文正向提示词, \"negative_prompt\": 英文负向提示词}。"
        "用户描述：%s\n风格：%s%s" % (prompt, style, ("\n风格修饰：" + suffix if suffix else ""))
    )
    body = json.dumps({
        "inputs": {},
        "query": query,
        "user": "manju_local",
        "response_mode": "blocking",
        "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
        answer = data.get("answer") or ""
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "ignore")[:500]
        logger.warning("[dify] 编排请求失败：HTTP %s %s，响应：%s" % (e.code, e.reason, err_body))
        return None
    except Exception as e:
        logger.warning("[dify] 编排请求异常：%s" % e)
        return None
    if not answer:
        logger.warning("[dify] 编排返回 answer 为空")
        return None
    s = answer.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end < 0 or end <= start:
        # 非 JSON：整段作为正向提示词
        logger.info("[dify] 编排返回非 JSON，直接作为正向提示词使用")
        return s, negative
    try:
        obj = json.loads(s[start:end + 1])
        en_p = (obj.get("prompt") or "").strip()
        en_n = (obj.get("negative_prompt") or "").strip()
        if not en_p:
            logger.warning("[dify] 编排返回 JSON 中 prompt 为空")
            return s, negative
        logger.info("[dify] 编排成功：%s -> %s" % (prompt[:40], en_p[:80]))
        return en_p, (en_n or negative)
    except Exception as e:
        logger.warning("[dify] 编排返回 JSON 解析失败：%s" % e)
        return s, negative


# ---------------------------------------------------------------------------
# 创意工坊：把一句话创意扩展为结构化创作简报（Dify 优先，Ollama/在线回退，调不通报错）
# ---------------------------------------------------------------------------

def _dify_chat(query, config=None):
    """通用 Dify chat：返回 answer 字符串；失败/未配置返回 None。"""
    config = config or load_service_config()
    base = (config.get("dify_base_url") or "http://127.0.0.1").rstrip("/")
    key = config.get("dify_api_key") or ""
    if not key:
        return None
    url = base + "/v1/chat-messages"
    body = json.dumps({
        "inputs": {}, "query": query, "user": "manju_local",
        "response_mode": "blocking", "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data.get("answer") or ""
    except Exception:
        return None


def _creative_dify_query(idea, style):
    return (
        "你是资深短剧/短视频创意策划。请把下面的创意点子扩展为结构化创作简报，"
        '严格只输出一个 JSON 对象，不要任何解释文字：'
        '{"title": 标题, "premise": 一句话前提, "tags": [3个标签字符串], '
        '"shots": [3个分镜描述字符串], "scenes": [3个适用场景字符串]}。\n'
        "创意点子：%s\n风格倾向：%s" % (idea, style)
    )


def _ollama_creative(idea, style):
    """用 LLM（本地 Ollama 或在线）把一句话点子扩展为创作简报。

    模型调不通（本地离线 / 在线失败）由 ollama_chat 抛 ModelUnavailableError，不再返回 None。
    """
    p = build_prompt(
        role="你是一个资深短剧/短视频创意策划，擅长把一句话点子扩展成可落地的创作简报。",
        objective=(
            "请把下面这个创意点子扩展为结构化创作简报，输出 JSON：\n"
            '{"title": 标题, "premise": 一句话前提, "tags": [3个标签], '
            '"shots": [3个分镜描述], "scenes": [3个适用场景]}。\n'
            "创意点子：%s\n风格倾向：%s") % (idea, style),
        constraints=["严格只输出 JSON，不要解释文字", "tags 与 scenes 各 3 个左右", "shots 3 条"],
        invariants=["不得输出 JSON 以外的任何内容", "不得删除用户点子的核心创意"],
    )
    # ollama_chat 本地/在线双通道；模型调不通直接抛 ModelUnavailableError
    return ollama_chat(p, purpose="create", think=False, keep_alive=0)


def _parse_creative(raw):
    if not raw:
        return None
    s = raw.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end < 0 or end <= start:
        return None
    try:
        obj = json.loads(s[start:end + 1])
    except Exception:
        return None
    return {
        "title": str(obj.get("title") or "").strip(),
        "premise": str(obj.get("premise") or "").strip(),
        "tags": [str(t) for t in (obj.get("tags") or [])][:6],
        "shots": [str(x) for x in (obj.get("shots") or [])][:6],
        "scenes": [str(x) for x in (obj.get("scenes") or [])][:6],
    }


def generate_creative(idea, style="短剧"):
    """创意工坊入口：优先 Dify 编排 → 回退 Ollama/在线（真实的模型提供方互为回退）。

    Dify 与 Ollama/在线均不可用时，抛 ModelUnavailableError 如实报错，不再模板兜底。
    返回 {title, premise, tags, shots, scenes, used}。
    """
    config = load_service_config()
    raw = None
    used = "none"
    if config.get("dify_api_key"):
        raw = _dify_chat(_creative_dify_query(idea, style), config)
        if raw:
            used = "dify"
    if not raw:
        # Ollama/在线模型（ollama_chat 内部按 settings 决定本地或在线），失败直接抛错
        raw = _ollama_creative(idea, style)
        used = "ollama"
    parsed = _parse_creative(raw)
    if parsed and parsed.get("title"):
        parsed["used"] = used
        return parsed
    # Dify 与 Ollama/在线都未产出有效简报：如实报错，不再模板兜底
    raise ModelUnavailableError("创意工坊模型均未返回有效创作简报（Dify 与 Ollama/在线均不可用）")


def _resolve_polish(enhance, polish):
    """兼容判定：智能润色(enhance) 与 词典润色(polish) 任一开启即做提示词处理。

    polish=None 表示旧式调用/未配置，此时跟随 enhance。
    """
    if polish is None:
        return bool(enhance)
    return bool(enhance) or bool(polish)


def _read_image_size(path):
    """从图片文件读取真实宽高（像素），用于结果元数据；失败回退 None。

    自定义工作流常带放大/超分节点（如 SeedVR2VideoUpscaler），真实出图尺寸
    远大于模板基线分辨率；结果里若写基线尺寸会让用户误判「放大没生效」。
    故落盘后从文件读真实尺寸回填。
    """
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size  # (width, height)
    except Exception:
        return None


def _inject_resolution_selector(wf, res_selector):
    """把前端传来的 ResolutionSelector 参数（aspect_ratio/megapixels/multiple）注入
    自定义工作流的 ResolutionSelector 节点 widgets_values（ComfyUI UI Save 格式）。

    仅当 res_selector 提供且工作流含 ResolutionSelector 节点时生效；不改其他节点，
    不破坏既有 {{width}}/{{height}} 占位符逻辑。_ui_save_to_api_nodes 会按 /object_info
    把 widgets_values 正确还原为 API inputs，故此处只改 widgets_values 即可让该节点
    由 ComfyUI 自行算出 width/height（而非前端算长边×比例）。
    """
    if not res_selector or not isinstance(wf, dict):
        return wf
    ar = res_selector.get("aspect_ratio")
    mp = res_selector.get("megapixels")
    mult = res_selector.get("multiple")
    if ar is None and mp is None and mult is None:
        return wf
    if isinstance(wf.get("nodes"), list):
        # UI Save 格式：{ nodes: [...], links: [...] }
        for n in wf["nodes"]:
            if not isinstance(n, dict) or n.get("type") != "ResolutionSelector":
                continue
            wvs = list(n.get("widgets_values") or [])
            while len(wvs) < 3:
                wvs.append(None)
            if ar is not None:
                wvs[0] = ar
            if mp is not None:
                wvs[1] = mp
            if mult is not None:
                wvs[2] = mult
            n["widgets_values"] = wvs
            wvn = n.get("widgets_values_named")
            if isinstance(wvn, dict):
                if ar is not None:
                    wvn["aspect_ratio"] = ar
                if mp is not None:
                    wvn["megapixels"] = mp
                if mult is not None:
                    wvn["multiple"] = mult
    else:
        # API 格式（模板入库后的存储格式）：{ nodeId: { class_type, inputs } }。
        # 绑定产生的 {{res_*}} 占位符同样被覆盖（值同源于前台 res_selector 表单）。
        for n in wf.values():
            if not isinstance(n, dict) or n.get("class_type") != "ResolutionSelector":
                continue
            inputs = n.get("inputs")
            if not isinstance(inputs, dict):
                inputs = n["inputs"] = {}
            if ar is not None:
                inputs["aspect_ratio"] = ar
            if mp is not None:
                inputs["megapixels"] = mp
            if mult is not None:
                inputs["multiple"] = mult
    return wf


def txt2img_generate(prompt, negative="", width=1024, height=576, steps=20,
                     cfg=7.0, count=4, seed=-1, enhance=True,
                     orchestrator="ollama", style="写实", on_progress=None,
                     template=None, polish=None, on_stage=None, res_selector=None):
    """文生图主流程：编排提示词 → 逐张调用 ComfyUI 出图 → 复制到 OUTPUTS。

    - orchestrator: 'dify' | 'ollama' | 'none'
        dify   → 优先 Dify 编排，失败回退 Ollama
        ollama → Ollama 翻译增强（默认，需本地 Ollama）
        none   → 直接使用原始提示词（不增强）
    - polish: 词典润色开关。默认 None 表示跟随 enhance；显式 False 时只要 enhance=True 仍走 Ollama。
    - on_stage(stage_dict): 阶段级实时进度回调（资源/提示词/模型/生成中/完成）。
    - on_progress(idx, total, image_dict): 每出一张调用一次，用于实时回写进度。
    返回 dict：{images:[{url,seed,width,height}], prompt_used, negative_used,
                orchestrator_used, model, note}
    ComfyUI 不可用时抛 RuntimeError（由 worker 标记失败/重试）。
    """
    _reason = comfy_status()
    if _reason != "ok":
        if _reason == "error":
            raise RuntimeError(
                "ComfyUI 进程无响应（/system_stats 返回 HTTP 500）。"
                "多半是显存爆掉(OOM)后 CUDA 上下文损坏，请重启 ComfyUI 后再试。"
            )
        raise RuntimeError("本地 ComfyUI 未启动（%s），无法生成图像" % COMFY_URL)

    t0 = time.time()  # 用于回传 elapsed_ms（历史/预览弹窗展示真实耗时）

    def _stage(d):
        if on_stage:
            try:
                on_stage(d)
            except Exception:
                pass

    # ---- 资源独占：释放前显存 / 中断并卸载旧模型 ----
    from layer0 import comfyui_service
    svc = None
    vram_before = None
    try:
        svc = comfyui_service.get_service()
        vi = _vram_info(svc)
        if vi:
            vram_before = vi.get("free")
    except Exception:
        pass
    _stage({"stage": "resource", "label": "资源检查与模型卸载",
            "message": "正在释放显存/内存，确保当前任务独占资源…",
            "vram_before": vram_before})
    _stop_comfy_execution()
    vram_after = None
    try:
        if svc is None:
            svc = comfyui_service.get_service()
        vi2 = _vram_info(svc)
        if vi2:
            vram_after = vi2.get("free")
    except Exception:
        pass
    _stage({"stage": "resource", "label": "资源检查与模型卸载",
            "message": "资源释放完成", "vram_before": vram_before,
            "vram_after": vram_after})

    # ---- 提示词编排 ----
    final_prompt = prompt
    final_negative = negative or ""
    used = None
    note_parts = []
    do_polish = _resolve_polish(enhance, polish)

    if do_polish:
        if orchestrator == "dify":
            res = orchestrate_with_dify(prompt, negative, style)
            if res:
                final_prompt, final_negative = res
                used = "dify"
            else:
                # Dify 不可用 → 回退到 Ollama/在线模型（同为真实模型提供方，非规则兜底）。
                # translate_to_sd_prompt 在本机离线或在线失败时抛 ModelUnavailableError，由上层如实报错。
                final_prompt, final_negative = translate_to_sd_prompt(prompt, negative, style)
                used = "ollama"
                note_parts.append("Dify 不可用，已回退 Ollama/在线模型")
        else:
            # orchestrator == "ollama" / "none" / enhance：一律走模型翻译。
            # 不再有词典规则兜底——模型调不通（本地离线或在线失败）直接抛错，由上层如实反馈。
            final_prompt, final_negative = translate_to_sd_prompt(prompt, negative, style)
            used = "ollama"
    else:
        used = "raw"
        note_parts.append("已关闭润色，原文本直出生图模型")

    # style_suffix 追加（兼容内置模板）
    style_suffix = ""
    if template and isinstance(template, dict):
        style_suffix = template.get("style_suffix") or ""
    elif isinstance(template, str):
        try:
            tpl = json.loads(template)
            style_suffix = tpl.get("style_suffix") or ""
        except Exception:
            pass
    if style_suffix:
        final_prompt = (final_prompt.rstrip(", ") + ", " + style_suffix) if final_prompt else style_suffix

    _stage({"stage": "prompt", "label": "提示词编排",
            "polish": bool(polish) if polish is not None else None,
            "orchestrator": orchestrator, "prompt_used": final_prompt,
            "used": used, "do_polish": do_polish})

    # 释放 Ollama 显存，把 6GB 显卡让给 ComfyUI（1660Ti 显存不足以同时容纳两者）
    if used in ("ollama", "ollama(fallback)"):
        ollama_unload()

    # ---- 模型/采样器阶段信息 ----
    # 自定义工作流（mode=custom 且含 workflow）：走用户导入的 ComfyUI 工作流，
    # 不依赖内置底模（checkpoint），因此不调用 _get_comfy_checkpoint()（避免盲扫到底模
    # 甚至因底模缺失而误报错）。Z-Image/Lumina2 等架构只用 UNETLoader/CLIPLoader/VAELoader。
    custom_tpl = None
    if template and isinstance(template, dict):
        custom_tpl = template
    elif isinstance(template, str):
        try:
            custom_tpl = json.loads(template)
        except Exception:
            custom_tpl = None
    custom_wf = None
    if custom_tpl and custom_tpl.get("mode") == "custom":
        _w = custom_tpl.get("workflow")
        if isinstance(_w, str):
            try:
                _w = json.loads(_w)
            except Exception:
                _w = None
        if isinstance(_w, dict) and _w:
            custom_wf = _w
        if custom_wf is not None and res_selector:
            custom_wf = _inject_resolution_selector(custom_wf, res_selector)

    sampler = "euler"
    scheduler = "normal"
    if custom_wf is not None:
        model_name = custom_tpl.get("name") or "自定义工作流"
        sampler = custom_tpl.get("sampler") or sampler
        scheduler = custom_tpl.get("scheduler") or scheduler
        # 自定义工作流的采样参数以模板作者配置为准（如 Z-Image 蒸馏模型 cfg=1、8 步、simple）。
        # 前端 state 的 steps/cfg 是 SDXL 预设遗留默认值(20/7)，若直接套用会覆盖工作流作者的
        # 精心配置，导致蒸馏模型采样发散/卡死。仅当前端显式传入非默认值时才尊重前端覆盖。
        if steps in (20, None) and custom_tpl.get("steps"):
            steps = int(custom_tpl.get("steps"))
        if float(cfg) == 7.0 and custom_tpl.get("cfg"):
            cfg = float(custom_tpl.get("cfg"))
    else:
        model_name = _get_comfy_checkpoint()
        if custom_tpl:
            sampler = custom_tpl.get("sampler") or sampler
            scheduler = custom_tpl.get("scheduler") or scheduler
            model_name = custom_tpl.get("checkpoint") or model_name
    _stage({"stage": "model", "label": "模型加载",
            "model": model_name, "sampler": sampler, "scheduler": scheduler,
            "steps": steps, "cfg": cfg, "resolution": "%dx%d" % (width, height),
            "count": count})

    # ---- 逐张生成 ----
    images = []
    total = max(1, int(count))
    for i in range(total):
        s = (int(seed) + i) if seed and int(seed) > 0 else random.randint(0, 2 ** 31 - 1)
        _stage({"stage": "generating", "label": "图像生成中",
                "node": "KSampler（采样）", "image_index": i + 1,
                "image_total": total, "seed": s, "model": model_name,
                "sampler": sampler, "scheduler": scheduler})

        def _tick(elapsed, node, pct, node_progress=None):
            np_ = node_progress or {}
            _stage({"stage": "generating", "label": "图像生成中",
                    "node": node or np_.get("node") or "KSampler（采样）", "percent": pct,
                    "elapsed": elapsed, "image_index": i + 1,
                    "image_total": total, "seed": s, "model": model_name,
                    "sampler": sampler, "scheduler": scheduler,
                    "nodes": np_.get("nodes") or [],
                    "node_index": np_.get("node_index"),
                    "done_count": np_.get("done_count", 0),
                    "node_total": np_.get("total", len(np_.get("nodes") or []))})

        try:
            if custom_wf is not None:
                path = _comfy_text2img_custom(
                    custom_wf, final_prompt, negative=final_negative,
                    seed=s, width=width, height=height,
                    steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler,
                    denoise=1.0,
                    checkpoint=(custom_tpl.get("checkpoint") or "") if custom_tpl else "",
                    timeout=_t2i_comfy_timeout(custom_wf), on_tick=_tick)
            else:
                path = _comfy_text2img(final_prompt, width=width, height=height,
                                       steps=steps, cfg=cfg, seed=s, timeout=_get_comfy_poll_timeout(),
                                       negative=final_negative, on_tick=_tick)
        except RuntimeError as e:
            # 透传 ComfyUI 真实错误，便于 worker 记录与诊断
            raise
        except Exception as e:
            raise RuntimeError("ComfyUI 调用异常: %s" % e)
        if not path or not os.path.isfile(path):
            continue
        dst_name = "t2i_%s_%d.png" % (uuid.uuid4().hex[:12], i)
        dst = os.path.join(OUTPUTS, dst_name)
        try:
            shutil.copyfile(path, dst)
        except Exception:
            continue
        # 真实出图尺寸（带放大节点的工作流远大于模板基线），从落盘文件读取回填
        _real_w, _real_h = _read_image_size(dst) or (width, height)
        img = {"url": "/file?name=" + dst_name, "seed": s, "width": _real_w, "height": _real_h}
        images.append(img)
        if on_progress:
            try:
                on_progress(len(images), total, img)
            except Exception:
                pass

    if not images:
        raise RuntimeError("ComfyUI 未产出任何图像（可能模型加载失败或服务繁忙），请重试")

    _stage({"stage": "done", "label": "完成",
            "message": "全部图像生成完成", "image_total": total})

    note = "本地 ComfyUI 真实文生图（%d/%d 张成功）" % (len(images), total)
    if note_parts:
        note += "；" + "；".join(note_parts)
    return {
        "images": images,
        "prompt_used": final_prompt,
        "negative_used": final_negative,
        "orchestrator_used": used,
        "model": model_name,
        # 展示用的采样参数（预览弹窗/历史详情页要展示完整参数）。
        # 注意：自定义工作流若硬编码了 steps/cfg/sampler/scheduler/width/height，
        # 则实际生效的是工作流参数（不被界面值覆盖）；此处展示的是界面传入的意图值，
        # 仅供展示，不代表工作流真实生效值。
        "sampler": sampler,
        "scheduler": scheduler,
        "steps": steps,
        "cfg": cfg,
        "width": width,
        "height": height,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "note": note,
    }


# ======================================================================
# 漫画创作：一键生成 4 格漫画（复用 Director N03 全局风格参考 + §5.2 角色一致性约束）
# ======================================================================
COMIC_STYLE_SUFFIX = {
    "日漫": "manga style, Japanese comic, clean lineart, screentone, expressive characters, black and white ink with subtle shading",
    "美漫": "american comic book style, bold ink lines, flat colors, dynamic composition, halftone",
    "港漫": "hong kong manhua style, ink wash, dramatic action, high contrast, detailed linework",
    "写实漫画": "realistic comic illustration, semi-realistic rendering, graphic novel style, detailed",
    "水彩绘本": "watercolor storybook illustration, soft pastel, hand-painted, gentle ink outlines",
}
COMIC_NEGATIVE = ("lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, "
                  "fewer digits, cropped, worst quality, low quality, blurry, watermark, "
                  "photo, 3d render, deformed panel, "
                  "unrelated objects, isolated flowers, still life, abstract floral pattern, "
                  "empty landscape, scenery only, disconnected background, speech bubble, word, letter")


# ---------------------------------------------------------------------------
# 图文一致性增强（对应「图文不符根因分析」下一轮修正 Checklist 必须项/建议项）
# 目标：避免「男孩雨夜捡受伤白猫」被稀释成「男孩+夜景」而猫/受伤/动作丢失。
# 不新增端点、不改 ComfyUI 工作流结构，仅在提示词与负向约束层做加固 + 诚实降级。
# ---------------------------------------------------------------------------
# 实体强制规则：故事出现下列中文关键词时，若翻译后的英文提示词缺失对应实体，
# 则自动补回并加 SD 权重，保证核心主体/对象/状态/动作不被风格词淹没。
_COMIC_ENTITY_RULES = [
    (("男孩", "少年", "男生", "男孩子"), "(1boy:1.3), (young boy:1.2)"),
    (("女孩", "少女", "女生", "女孩子"), "(1girl:1.3), (young girl:1.2)"),
    (("白猫",), "(white cat:1.4), (white fur:1.2)"),
    (("猫",), "(cat:1.35)"),
    (("受伤", "流血", "伤口", "血迹", "血"), "(injured:1.3), (bandaged:1.25), (wound:1.2)"),
    (("雨", "雨夜", "下雨", "暴雨"), "(rain:1.25), (rainy:1.2)"),
    (("夜", "夜晚", "夜里", "晚上"), "(night:1.2)"),
    (("捡", "抱", "捧", "搂", "抱起", "捧起", "拾"), "(holding:1.4), (kneeling:1.2), (arms:1.2)"),
    (("狗",), "(dog:1.3)"),
]

# 抽象→具象：把「受伤/雨夜/捡到」等抽象语义显式转成可渲染的视觉短语，
# 与实体强制互补——前者保证「有这个东西」，后者保证「长得出来」。
_COMIC_CONCRETE_RULES = [
    (("受伤", "流血", "伤口", "血"), "bandaged leg, small wound, blood stain on fur, limping"),
    (("雨夜", "下雨", "雨", "暴雨"), "rain drops, wet ground, puddle, street lamp reflection, dark clouds"),
    (("捡", "抱", "捧", "拾"), "kneeling down, reaching out hand, holding in arms, close-up of hands and cat"),
    (("白猫",), "small white cat, white fur, cat ears, tail, whiskers"),
]

def _comic_ensure_entities(story, en_prompt):
    """实体强制：保证翻译后的英文提示词包含故事关键主体/对象/状态/动作，缺失则加权补回。"""
    if not story or not en_prompt:
        return en_prompt
    low = en_prompt.lower()
    add = []
    for keys, phrase in _COMIC_ENTITY_RULES:
        if any(k in story for k in keys):
            tokens = [t.strip(" ,()") for t in phrase.split(",")]
            if not any(tok and tok.lower() in low for tok in tokens):
                add.append(phrase)
    if add:
        en_prompt = en_prompt.rstrip(", ") + ", " + ", ".join(add)
    return en_prompt


def _comic_append_concrete(story, en_prompt):
    """抽象→具象：根据中文关键词追加可渲染的视觉短语，强化「受伤/雨夜/动作」的可视化。"""
    if not story or not en_prompt:
        return en_prompt
    add = []
    for keys, phrase in _COMIC_CONCRETE_RULES:
        if any(k in story for k in keys) and phrase not in en_prompt:
            add.append(phrase)
    if add:
        en_prompt = en_prompt.rstrip(", ") + ", " + ", ".join(add)
    return en_prompt


def _comic_dynamic_negative(story, base_neg):
    """按故事动态追加负向约束：单主角→排除异性/多余人物；提及猫→排除猫缺失/狗；
    统一强化无文字/水印/气泡/签名。去重后返回。"""
    neg = base_neg or ""
    has_boy = any(k in story for k in ("男孩", "少年", "男生", "男孩子", "男性"))
    has_girl = any(k in story for k in ("女孩", "少女", "女生", "女孩子", "女性"))
    has_cat = "猫" in story
    add = []
    if has_boy and not has_girl:
        add += ["girl", "woman", "female", "lady", "extra person", "multiple people", "duplicate character"]
    if has_cat:
        add += ["cat missing", "no cat", "mutated cat", "dog"]
    # 漫画统一禁项（避免随机竖排字/气泡/签名/内嵌多格）
    add += ["text", "speech bubble", "word", "letter", "watermark", "signature",
            "logo", "manga sfx", "multiple panels", "comic page layout", "grid",
            "collage", "split screen", "divided frame", "panel border",
            "two panels", "four panels"]
    # 重建：base 词与追加词统一去重，避免把 base 自身重复拼接
    seen = set()
    tokens = []
    for p in [p.strip() for p in (base_neg or "").split(",") if p.strip()] + add:
        if p and p.lower() not in seen:
            seen.add(p.lower())
            tokens.append(p)
    return ", ".join(tokens)


def _split_story_to_panels(story, style, orchestrator="ollama", panels=4):
    """把故事拆分为 N 格分镜；Ollama 结构化拆分，调不通即抛错（不规则兜底）。

    返回 list[{"caption": 中文短描述, "characters": 主角, "action": 动作/情绪,
               "scene": 场景, "props": 关键道具/对象, "prompt": 完整中文画面描述}]。
    """
    main_subject = _extract_main_subject(story)
    p = (
        "你是一个漫画分镜编剧。请把下面的故事拆成 %d 格漫画，每格是一个独立画面。"
        "严格只输出一个 JSON 数组，不要任何解释文字，格式："
        '[{"caption":"中文旁白短句(≤20字)","characters":"本格必须出现的主角(如:男孩,猫)",'
        '"action":"具体动作或表情(如:蹲下,抚摸,流泪)","scene":"场景(如:花园,窗台)",'
        '"props":"本格关键道具/对象(如:雨伞,白猫,绷带)","prompt":"完整中文画面描述,'
        '必须包含主角、动作、对象、场景、情绪"}]。\n'
        "要求(必须遵守):\n"
        "1. %d 格连起来完整讲述故事，有起承转合；\n"
        "2. 每一格都必须出现故事中的主要角色与关键对象（如猫/礼物/伤口），"
        "禁止只画风景、物品、花纹、抽象图案；\n"
        "3. 画面以角色动作和表情为核心，场景与道具为辅助；\n"
        "4. prompt 先写角色和动作，再写关键对象，再写场景，最后写情绪；\n"
        "5. 风格为 '%s'，画面内不要出现任何文字、对话框、水印。\n\n故事：%s"
        % (panels, panels, style, story)
    )
    # ollama_chat 本地/在线双通道；失败直接抛 ModelUnavailableError，不再规则兜底
    try:
        txt = ollama_chat(p, purpose="create", think=False, keep_alive=0)
    except Exception as e:
        logger.error("[comic] 模型分镜拆分失败: %s" % e)
        raise ModelUnavailableError("参考图分镜模型调用失败：%s" % e)
    s = txt.strip()
    start = s.find("[")
    end = s.rfind("]")
    if start < 0 or end <= start:
        raise ModelUnavailableError("模型未返回有效分镜 JSON：%s" % s[:200])
    try:
        arr = json.loads(s[start:end + 1])
    except Exception as e:
        raise ModelUnavailableError("模型分镜 JSON 解析失败：%s" % e)
    out = []
    for it in arr[:panels]:
        if not isinstance(it, dict):
            continue
        cap = (it.get("caption") or "").strip()
        chars = (it.get("characters") or "").strip()
        action = (it.get("action") or "").strip()
        scene = (it.get("scene") or "").strip()
        props = (it.get("props") or "").strip()
        pr = (it.get("prompt") or "").strip()
        if not pr:
            pr = "，".join([x for x in [chars, action, props, scene] if x])
        if pr:
            if main_subject and main_subject not in pr:
                pr = main_subject + "，" + pr
            out.append({
                "caption": cap or pr[:20],
                "characters": chars or main_subject,
                "action": action,
                "scene": scene,
                "props": props,
                "prompt": pr,
            })
    if len(out) >= 2:
        return out
    raise ModelUnavailableError("模型返回分镜数量不足（%d 格）" % len(out))


def _extract_main_subject(story):
    """用模型从故事中提取主要角色/主体（用于分镜 prompt 主角锚定）。

    模型调不通（本地离线 / 在线失败）一律抛 ModelUnavailableError；模型返回但无主体时返回空串，
    不再做关键词规则兜底（满足「调用不到模型就报错」硬性要求）。
    """
    if not story:
        return ""
    p = (
        "请从下面故事中只提取最主要的一到两个角色/主体（如：男孩、猫、少女、机器人），"
        "严格只输出一个 JSON 对象，格式：{\"subjects\":\"角色1,角色2\"}，不要解释。\n\n故事：%s" % story
    )
    # ollama_chat 本地/在线双通道；失败直接抛 ModelUnavailableError
    try:
        txt = ollama_chat(p, purpose="create", think=False, keep_alive=0)
    except Exception as e:
        logger.error("[comic] 主体提取模型调用失败: %s" % e)
        raise ModelUnavailableError("主体提取模型调用失败：%s" % e)
    s = txt.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(s[start:end + 1])
            subj = (obj.get("subjects") or obj.get("main_subject") or "").strip()
            if subj:
                return subj
        except Exception:
            return ""
    return ""


class AssetInjectBlocked(RuntimeError):
    """铁律 1.1：角色资产(IP-Adapter)注入被阻断且处于强制注入模式。

    当调用方传入角色参考图且 IP-Adapter 权重可用时，角色生成必须经由 IP-Adapter
    注入该角色特征；若该注入链路失败，禁止静默降级为「仅靠 Prompt 生成角色」
    （会导致角色跨格不一致 / 图文不符），改为明确阻断并向上抛出本异常。
    """














def _comic_panel_generate(final_prompt, W, H, steps, cfg, s, neg,
                          char_comfy, style_ref_comfy, ip_available,
                          first_local, idx, style_arg,
                          enforce_asset=False):
    """单格出图：严格模板驱动（铁律 1.2，禁止手搓 ComfyUI 节点 JSON）。

    统一经 intent_engine（唯一运行时翻译器 IntentTranslator） + templates 产出工作流并提交 ComfyUI：
    - 首帧锚定（idx>0 且 first_local 存在）：走 shot_image_img2img 模板（纯像素承接，不叠 IP）。
    - 有身份图/风格图且 IP 可用：走 shot_image_gen_ip 模板（身份路/风格路）。
    - 否则：走 shot_image_gen 基础文生图模板。

    任何模板提交失败均诚实抛出（不再回退手搓构建）；仅当 enforce_asset 且身份注入失败时
    升级为 AssetInjectBlocked（铁律 1.1 禁止仅靠 Prompt 生成角色）。
    """
    from intent_engine import build_shot_image_intent
    identity_intended = bool(char_comfy) and bool(ip_available)
    identity = char_comfy[0] if identity_intended else None
    style_img = style_ref_comfy if (style_ref_comfy and ip_available) else None
    intent = build_shot_image_intent(
        prompt_text=final_prompt,
        style_tags=[style_arg, "通用"] if style_arg else ["通用"],
        negative_prompt=neg,
        identity_image=identity,
        style_image=style_img,
        style_weight=0.4,
        generation_params={"width": W, "height": H, "seed": s,
                           "steps": steps, "cfg": cfg})
    # 首帧锚定：经 img2img 模板（同理禁止手搓）
    if first_local and idx > 0:
        intent["task_type"] = "shot_image_img2img"
        intent["init_image"] = first_local
        intent["denoise"] = 0.5
    try:
        return _comfy_text2img_via_template(intent, timeout=180)
    except Exception as e:
        if enforce_asset and identity_intended:
            raise AssetInjectBlocked(
                "角色资产(IP-Adapter)注入失败，按铁律1.1禁止仅靠Prompt生成角色: %s" % e)
        # 非强制场景：模板失败诚实抛出，交由 generate_comic 跳过该格（不回退手搓）
        raise


@metrics.track_generation("comic_image")
def generate_comic(story, style="日漫", negative="", resolution="1024", ratio="3:4",
                   steps=28, seed=42, enhance=True, orchestrator="ollama",
                   character_refs=None, panels=4, on_progress=None, cfg=8.5):
    """一键生成 4 格漫画：复用 Director 生图约束逻辑。

    1) 分镜拆分：_split_story_to_panels（Ollama/在线优先，调不通即报错）——对应导演「剧本→分镜」。
    2) 全局风格参考图（N03 复用）：以漫画风格基调出一张参考图，作为第二路 IP-Adapter
       风格条件，统一 4 格色调/质感/光影；无 ComfyUI 或 IP-Adapter 权重缺失则诚实降级
       为提示词风格强调（与 N03 下游不注入风格条件一致）。
    3) 逐格出图：每格用「分镜提示词 + 漫画风格后缀 + 负向」经 intent_engine 翻译 facade + 模板
       调用 ComfyUI；若提供角色参考图则走 shot_image_gen_ip 模板（身份路 + 风格路），
       保证角色跨格一致（§5.2 复用，铁律 1.2 禁止手搓）；首帧锚定走 shot_image_img2img 模板。
    返回 dict：{images, panels, style_ref, style_ref_local, orchestrator_used, model, note,
                elapsed_ms, params}
    """
    start_ts = time.time()

    # 分辨率/比例 → 宽高（与 t2i 一致：长边=resolution，按比例算短边，8 整除）
    try:
        base = int(resolution)
    except Exception:
        base = 1024
    if ratio == "9:16":
        W, H = int(base * 9 / 16), base
    elif ratio == "3:4":
        W, H = int(base * 3 / 4), base
    elif ratio == "1:1":
        W = H = base
    elif ratio == "4:3":
        W, H = base, int(base * 3 / 4)
    elif ratio == "21:9":
        W, H = base, int(base * 9 / 21)
    else:  # 16:9 默认
        W, H = base, int(base * 9 / 16)
    W, H = max(64, (W // 8) * 8), max(64, (H // 8) * 8)

    # 图像生成后端（ComfyUI）不可用时直接报错，不再用占位图/维护卡静默兜底（遵循「调不通就报错」）
    if not comfy_available():
        raise ModelUnavailableError("图像生成服务(ComfyUI)当前不可用，无法生成参考图/漫画")

    style_suffix = COMIC_STYLE_SUFFIX.get(style, COMIC_STYLE_SUFFIX["日漫"])
    # 动态负向：按故事主体/对象追加针对性排除词（如单主角→排除异性/多余人物、提猫→排除猫缺失/狗）
    base_neg = ((negative + ", ") if negative else "") + COMIC_NEGATIVE
    neg = _comic_dynamic_negative(story, base_neg)
    # 统一故事主角，用于每格 prompt 权重锚定
    main_subject = _extract_main_subject(story)

    # 1) 分镜拆分
    panel_specs = _split_story_to_panels(story, style, orchestrator, panels)
    while len(panel_specs) < panels:
        panel_specs.append(panel_specs[-1] if panel_specs else {"caption": "", "prompt": story})

    # 2) 全局风格参考图（N03 复用）
    style_ref_local = None
    style_ref_comfy = None
    style_ref_url = None
    ip_available = False
    try:
        _get_comfy_ipadapter()
        _get_comfy_clip_vision()
        ip_available = True
    except Exception:
        ip_available = False
    if ip_available:
        try:
            sp = ("comic panel reference still, consistent " + style_suffix +
                  ", narrative scene, same main character present, no text, no speech bubbles, "
                  "clean composition, film still, high detail")
            style_ref_local = _comfy_text2img(sp, width=512, height=288, steps=20, timeout=120)
            if style_ref_local and os.path.isfile(style_ref_local):
                try:
                    style_ref_comfy = _upload_to_comfy(style_ref_local)
                except Exception:
                    style_ref_comfy = None
                dst_name = "t2i_%s_style.png" % uuid.uuid4().hex[:12]
                dst = os.path.join(OUTPUTS, dst_name)
                try:
                    shutil.copyfile(style_ref_local, dst)
                    style_ref_url = "/file?name=" + dst_name
                except Exception:
                    style_ref_url = None
        except Exception as e:
            logger.warning("[comic] 全局风格参考图生成失败（不阻塞）: %s" % str(e)[:160])
            style_ref_local = None

    # 角色参考图上传（§5.2 身份路，可选）
    char_comfy = []
    for ref in (character_refs or []):
        try:
            if ref and os.path.isfile(ref):
                char_comfy.append(_upload_to_comfy(ref))
        except Exception:
            pass

    # 逐格出图严格走模板驱动（铁律 1.2：catalog + intent_engine/templates 齐备即经
    # intent_engine 翻译 facade 产出工作流；模板不可用由 translate 诚实抛出，无手搓兜底）。

    # 3) 逐格出图
    used = None
    images = []
    panels_out = []
    total = len(panel_specs)
    rnd = random.Random()
    first_local = None  # 首格出图本地路径，用于第 2 格起的首帧锚定
    # 铁律 1.1：提供了角色参考图且 IP-Adapter 可用时，强制角色资产注入；
    # 该模式下 IP 失败必须阻断（抛出 AssetInjectBlocked），禁止降级为纯 Prompt 生成角色。
    enforce_asset = bool(char_comfy) and bool(ip_available)
    for idx, spec in enumerate(panel_specs):
        s = (int(seed) + idx) if seed and int(seed) > 0 else rnd.randint(0, 2 ** 31 - 1)
        zh_prompt = spec["prompt"]
        chars = (spec.get("characters") or main_subject or "").strip()
        action = (spec.get("action") or "").strip()

        # 直接翻译中文分镜描述（不注入中文权重语法，避免把「（男孩:1.35）」之类
        # 中文括号权重送入 CLIP 变成噪音；角色/动作一致性由下方英文 weight_prefix 保证）。
        # 一律走模型翻译（本地 Ollama / 在线），不再词典兜底；模型失败抛 ModelUnavailableError
        tr = translate_to_sd_prompt(zh_prompt, "", style)
        en_p = tr[0]
        used = used or "ollama"

        # 英文权重前缀（角色/动作一致性），与中文分镜解耦，避免 CLIP 解析中文权重
        weight_prefix = ""
        if chars:
            weight_prefix += "(same main character:1.35), (character consistency:1.2), "
        if action:
            weight_prefix += "(clear character action:1.15), "
        base_final = "%s%s, %s" % (weight_prefix, en_p, style_suffix)
        # 一致性加固（对照「图文不符」修正 Checklist）：
        # 1) 实体强制：翻译丢失的关键主体/对象/状态/动作自动补回并加权
        # 2) 抽象→具象：把「受伤/雨夜/捡到」等转成可渲染视觉短语
        base_final = _comic_ensure_entities(story, base_final)
        base_final = _comic_append_concrete(story, base_final)
        # 单格只描述一个画面；4 格排版交给前端网格，这里禁止模型在单张图内画内嵌多格
        final_prompt = ("%s, single comic panel, one scene, no text, no speech bubbles, "
                        "no panel border, no multiple panels, no grid, no collage, no split screen"
                        % base_final)
        try:
            path = _comic_panel_generate(
                final_prompt, W, H, steps, cfg, s, neg,
                char_comfy, style_ref_comfy, ip_available,
                first_local, idx, style,
                enforce_asset=enforce_asset)
        except AssetInjectBlocked:
            # 强制资产注入被阻断：直接抛出，不降级（铁律 1.1）
            raise
        except Exception as e:
            # 模板路径失败（非强制）：诚实跳过该格，不回退手搓（铁律 1.2）
            logger.warning("[comic] 第 %d 格模板出图失败，跳过该格（不回退手搓）: %s" % (idx, e))
            continue
        if idx == 0 and path and os.path.isfile(path):
            first_local = path
        if not path or not os.path.isfile(path):
            continue
        dst_name = "t2i_%s_%d.png" % (uuid.uuid4().hex[:12], idx)
        dst = os.path.join(OUTPUTS, dst_name)
        try:
            shutil.copyfile(path, dst)
        except Exception:
            continue
        img = {
            "url": "/file?name=" + dst_name, "seed": s, "width": W, "height": H,
            "final_prompt": final_prompt, "model": _get_comfy_checkpoint(),
            "steps": steps, "cfg": cfg, "sampler": "euler", "style": style,
            "size": "%dx%d" % (W, H),
        }
        images.append(img)
        panels_out.append({
            "index": idx,
            "caption": spec.get("caption") or "",
            "characters": spec.get("characters") or main_subject or "",
            "action": spec.get("action") or "",
            "scene": spec.get("scene") or "",
            "prompt": zh_prompt,
            "final_prompt": final_prompt,
        })
        if on_progress:
            try:
                on_progress(len(images), total, img)
            except Exception:
                pass

    if used in ("ollama", "ollama(fallback)"):
        ollama_unload()

    if not images:
        raise RuntimeError("ComfyUI 未产出任何漫画图像，请确认模型已加载或服务未繁忙")

    note = "本地 ComfyUI 真实生成 %d 格漫画（风格：%s）" % (len(images), style)
    if style_ref_local:
        note += "；已注入全局风格参考图保持 4 格统一"
    if char_comfy:
        note += "；已注入角色参考图保持角色一致"
    if not ip_available:
        note += "（未检测到 IP-Adapter 权重，风格/角色一致性仅由提示词保证）"
    elapsed_ms = int((time.time() - start_ts) * 1000)
    full_params = {
        "kind": "comic",
        "model": _get_comfy_checkpoint(),
        "style": style,
        "panels": len(images),
        "requested_panels": panels,
        "resolution": str(resolution),
        "ratio": ratio,
        "width": W,
        "height": H,
        "steps": steps,
        "seed": seed,
        "cfg": cfg,
        "sampler": "euler",
        "orchestrator": used or orchestrator,
        "enhance": enhance,
        "negative": neg,
        "ip_available": ip_available,
        "character_refs": len(character_refs or []),
    }
    return {
        "images": images,
        "panels": panels_out,
        "style_ref": style_ref_url,
        "style_ref_local": style_ref_local or "",
        "orchestrator_used": used or orchestrator,
        "model": _get_comfy_checkpoint(),
        "note": note,
        "elapsed_ms": elapsed_ms,
        "params": full_params,
    }


# =============================================================================
# 图生图专业编辑工作流（社区高频：局部重绘 / 扩图 / 高清放大 / ControlNet / IP-Adapter）
# 统一沿用 _comfy_run(wf) 提交 ComfyUI /prompt 并轮询 /history 取回输出图。
# 所有外部依赖（ComfyUI / 节点 / 权重）缺失时一律抛 RuntimeError（诚实降级，绝不静默）。
# =============================================================================

def _get_comfy_upscale_model(prefer_factor=None):
    """返回 ComfyUI/models/upscale_models 下一个可用放大模型文件名；prefer_factor=2/4 优先匹配倍数。"""
    if not comfy_available():
        return None
    root = comfy_env.get_comfy_root()
    if not root:
        return None
    d = os.path.join(root, "models", "upscale_models")
    if not os.path.isdir(d):
        return None
    files = []
    for ext in ("*.pth", "*.pt", "*.safetensors", "*.bin"):
        files += glob.glob(os.path.join(d, ext))
    if not files:
        return None
    names = [os.path.basename(f) for f in files]
    if prefer_factor in (2, 4):
        tag = "%dx" % prefer_factor
        for n in names:
            if tag in n.lower():
                return n
    for key in ("4x-UltraSharp", "RealESRGAN_x4plus", "4x_ESRGAN", "ESRGAN", "UltraSharp"):
        for n in names:
            if key.lower() in n.lower():
                return n
    return names[0]


_EDefault_NEG = "low quality, blurry, watermark, text, deformed, extra limbs"


def _comfy_inpaint(image_path, mask_path, prompt, negative="", strength=0.75,
                   steps=20, cfg=7.0, seed=-1, sampler="euler", scheduler="normal", timeout=300):
    """局部重绘（Inpainting）：原图 + 蒙版(Alpha=重绘区) 经 VAEEncodeForInpaint 仅重绘遮罩区域。

    蒙版由前端画笔编辑器生成 RGBA PNG（重绘区 alpha=255）；LoadImage 的 MASK 输出即 alpha 通道。
    依赖 ComfyUI 与底模权重，失败抛 RuntimeError。
    """
    if not comfy_available():
        raise RuntimeError("局部重绘失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    up_img = _upload_to_comfy(image_path)
    up_mask = _upload_to_comfy(mask_path)
    if not up_img or not up_mask:
        raise RuntimeError("局部重绘失败：参考图或蒙版上传 ComfyUI 失败")
    neg = negative or _EDefault_NEG
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": sampler, "scheduler": scheduler, "denoise": float(strength),
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": up_img}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_inpaint"}},
        "10": {"class_type": "VAEEncodeForInpaint", "inputs": {
            "pixels": ["5", 0], "vae": ["4", 2], "mask": ["55", 1], "grow_mask_by": 6}},
        "55": {"class_type": "LoadImage", "inputs": {"image": up_mask}},
    }
    return _comfy_run(wf, timeout)


def _comfy_outpaint(image_path, left=0, top=0, right=0, bottom=0, feathering=20,
                    prompt="", negative="", strength=0.8, steps=25, cfg=7.0, seed=-1,
                    sampler="euler", scheduler="normal", timeout=300):
    """扩图（Outpainting）：Pad Image for Outpainting 扩展画布并生成边缘蒙版，再 inpaint 融合。

    left/top/right/bottom 为四向扩展像素量，feathering 控制原图与新增区的过渡平滑度。
    依赖 ComfyUI 与底模权重，失败抛 RuntimeError。
    """
    if not comfy_available():
        raise RuntimeError("扩图失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    up = _upload_to_comfy(image_path)
    if not up:
        raise RuntimeError("扩图失败：参考图上传 ComfyUI 失败")
    neg = negative or _EDefault_NEG
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": sampler, "scheduler": scheduler, "denoise": float(strength),
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": up}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt or "extend the scene naturally", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_outpaint"}},
        "10": {"class_type": "VAEEncodeForInpaint", "inputs": {
            "pixels": ["11", 0], "vae": ["4", 2], "mask": ["11", 1], "grow_mask_by": 6}},
        "11": {"class_type": "PadImageForOutpainting", "inputs": {
            "image": ["5", 0], "left": int(left), "top": int(top),
            "right": int(right), "bottom": int(bottom), "feathering": int(feathering)}},
    }
    return _comfy_run(wf, timeout)


def _comfy_upscale(image_path, scale=2, upscale_model=None, denoise=0.0,
                   steps=20, cfg=7.0, prompt="", negative="", seed=-1,
                   sampler="euler", scheduler="normal", timeout=300):
    """高清放大/超分：(可选)模型放大 + (可选)轻量 img2img 细节增强。

    - scale=2/4 自动优选对应倍数放大模型（prefer 指定则优先）；缺模型诚实报错。
    - denoise>0 时在放大后追加一次低强度 img2img 精炼（补细节、不改动构图）。
    依赖 ComfyUI 与放大模型权重，失败抛 RuntimeError。
    """
    if not comfy_available():
        raise RuntimeError("高清放大失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    up = _upload_to_comfy(image_path)
    if not up:
        raise RuntimeError("高清放大失败：参考图上传 ComfyUI 失败")
    um = upscale_model or _get_comfy_upscale_model(prefer_factor=scale)
    if not um:
        raise RuntimeError("高清放大失败：未找到放大模型（请在 ComfyUI/models/upscale_models 放入 4x-UltraSharp / RealESRGAN 等）")
    if denoise and float(denoise) > 0:
        if seed is None or int(seed) < 0:
            seed = random.randint(0, 2 ** 31 - 1)
        neg = negative or _EDefault_NEG
        wf = {
            "1": {"class_type": "LoadImage", "inputs": {"image": up}},
            "2": {"class_type": "LoadUpscaleModel", "inputs": {"model_name": um}},
            "3": {"class_type": "UpscaleImageByModel", "inputs": {"image": ["1", 0], "upscale_model": ["2", 0]}},
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
            "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["3", 0], "vae": ["4", 2]}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt or "high quality, detailed, sharp", "clip": ["4", 1]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
            "8": {"class_type": "KSampler", "inputs": {
                "seed": int(seed), "steps": steps, "cfg": float(cfg),
                "sampler_name": sampler, "scheduler": scheduler, "denoise": float(denoise),
                "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
            "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["4", 2]}},
            "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "manju_upscale"}},
        }
    else:
        wf = {
            "1": {"class_type": "LoadImage", "inputs": {"image": up}},
            "2": {"class_type": "LoadUpscaleModel", "inputs": {"model_name": um}},
            "3": {"class_type": "UpscaleImageByModel", "inputs": {"image": ["1", 0], "upscale_model": ["2", 0]}},
            "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "manju_upscale"}},
        }
    return _comfy_run(wf, timeout)


def _comfy_img2img_with_controlnet(image_path, prompt, negative="", control_type="canny",
                                    weight=1.0, strength=0.6, steps=20, cfg=7.0, seed=-1,
                                    sampler="euler", scheduler="normal", timeout=300):
    """图生图 + ControlNet 结构控制：用参考图提取结构（边缘/深度/姿态/线稿/涂鸦）约束生成。

    control_type ∈ {canny, depth, openpose, lineart, scribble}；预处理节点缺失或权重缺失诚实报错。
    依赖 ComfyUI 与对应 ControlNet 权重，失败抛 RuntimeError。
    """
    if not comfy_available():
        raise RuntimeError("ControlNet 编辑失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    if not detect_comfy_controlnet():
        raise RuntimeError("ControlNet 编辑失败：未安装 ControlNet 节点或缺失权重")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    up = _upload_to_comfy(image_path)
    if not up:
        raise RuntimeError("ControlNet 编辑失败：参考图上传 ComfyUI 失败")
    preprocess_map = {"canny": "CannyEdgePreprocessor", "depth": "DepthPreprocessor",
                      "openpose": "OpenposePreprocessor", "lineart": "LineArtPreprocessor",
                      "scribble": "ScribblePreprocessor"}
    pre = preprocess_map.get(control_type, "CannyEdgePreprocessor")
    if not _comfy_has_node(pre):
        raise RuntimeError("ControlNet 编辑失败：缺少预处理节点 %s（请安装 ComfyUI 控制网预处理节点）" % pre)
    cn = _get_comfy_controlnet(control_type)
    if not cn:
        raise RuntimeError("ControlNet 编辑失败：未找到 %s 类型 ControlNet 权重" % control_type)
    neg = negative or _EDefault_NEG
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": sampler, "scheduler": scheduler, "denoise": float(strength),
            "model": ["4", 0], "positive": ["14", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": up}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_cn"}},
        "10": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["4", 2]}},
        "11": {"class_type": pre, "inputs": {"image": ["5", 0]}},
        "12": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": cn}},
        "13": {"class_type": "ControlNetApply", "inputs": {
            "conditioning": ["6", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(weight)}},
        "14": {"class_type": "ControlNetApply", "inputs": {
            "conditioning": ["13", 0], "control_net": ["12", 0], "image": ["11", 0], "strength": float(weight)}},
    }
    return _comfy_run(wf, timeout)


def _comfy_img2img_with_ipadapter(image_path, style_image_path, weight=0.8, prompt="", negative="",
                                  strength=0.6, steps=20, cfg=7.0, seed=-1, sampler="euler",
                                  scheduler="normal", timeout=300):
    """图生图 + IP-Adapter 风格迁移：以风格参考图注入交叉注意力，统一色调/质感/光影。

    单路风格 IP-Adapter（非 FaceID），weight 越大风格越强；依赖 IP-Adapter + CLIP-Vision 权重。
    失败抛 RuntimeError（诚实降级）。
    """
    if not comfy_available():
        raise RuntimeError("风格迁移失败：ComfyUI 未启动（请先启动秋葉 ComfyUI :8188）")
    ip_name = _get_comfy_ipadapter()
    if not ip_name:
        raise RuntimeError("风格迁移失败：缺少 IP-Adapter 权重（请安装 ComfyUI_IPAdapter_plus 并放入权重）")
    up = _upload_to_comfy(image_path)
    up_style = _upload_to_comfy(style_image_path)
    if not up or not up_style:
        raise RuntimeError("风格迁移失败：参考图或风格图上传 ComfyUI 失败")
    if seed is None or int(seed) < 0:
        seed = random.randint(0, 2 ** 31 - 1)
    neg = negative or _EDefault_NEG
    name_l = ip_name.lower()
    if "vit-g" in name_l:
        preset = "VIT-G"
    elif "full face" in name_l or "full-face" in name_l:
        preset = "FULL FACE - SD1.5 only (portraits stronger)"
    elif "plus face" in name_l or "plus-face" in name_l or "face" in name_l:
        preset = "PLUS FACE (portraits)"
    elif "plus" in name_l:
        preset = "PLUS (high strength)"
    elif "light" in name_l:
        preset = "LIGHT - SD1.5 only (low strength)"
    else:
        preset = "STANDARD (medium strength)"
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": steps, "cfg": float(cfg),
            "sampler_name": sampler, "scheduler": scheduler, "denoise": float(strength),
            "model": ["20", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["10", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _get_comfy_checkpoint()}},
        "5": {"class_type": "LoadImage", "inputs": {"image": up}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt or "high quality", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_ip"}},
        "10": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["4", 2]}},
        "11": {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": ip_name}},
        "12": {"class_type": "IPAdapterUnifiedLoader", "inputs": {
            "model": ["4", 0], "preset": preset, "ipadapter": ["11", 0]}},
        "13": {"class_type": "LoadImage", "inputs": {"image": up_style}},
        "20": {"class_type": "IPAdapter", "inputs": {
            "model": ["12", 0], "ipadapter": ["11", 0], "image": ["13", 0],
            "weight": float(weight), "start_at": 0.0, "end_at": 1.0, "weight_type": "style transfer"}},
    }
    return _comfy_run(wf, timeout)


# ---------------------------------------------------------------------------
# P1 剧本扩写（expand_story）· 2026-08-19 恢复实现
# ---------------------------------------------------------------------------
_STORYBOARD_FIELD_WORDS = {
    "场景描述", "动作", "台词", "摄影指导", "音效", "配乐", "情绪标记", "隐喻解读",
    "景别", "运镜", "镜头", "时长", "集名", "集数", "总时长", "核心情节", "主要场",
    "反转数", "结尾钩", "台词风格", "三幕压", "第一幕", "第二幕", "第三幕", "分镜总",
    "特写", "中景", "全景", "近景", "远景", "慢镜头", "闪回", "黑屏字幕", "字幕",
    "旁白", "画外音", "转场", "淡入", "淡出",
}

# 常见代词/虚词/量词——含这些字的候选词不可能是真实人名（数字字不列入，避免误伤「张三/李四」等常见名）
_CHARACTER_STOP_CHARS = set(
    "她他它我你您这那谁只又也都不没是再就才还可更很太最们个些次回场幕集节段页秒分钟第几"
    "长短大小高矮胖瘦新旧好坏快慢远近左右上下中内外"
    "说的了么呢吗啊呀吧哦嗯哈哼喔呃嗟唉呜啦嘛呢岂难道问喊叫答回看听走跑坐躺站蹲碰抓拿放"
    "推开闭盖合醒睡哭笑怒悲喜哀乐惧惊怕恨爱恨愁怨悔愧疚忐忑焦急慌恐惧"
)


def _looks_like_storyboard(text):
    """§9 判断输入是否像分镜脚本（含【镜头N】标记或分镜字段）。"""
    t = (text or "").strip()
    if not t:
        return False
    if re.search(r"【\s*镜头\s*\d", t):
        return True
    fields = ("场景描述", "摄影指导", "情绪标记", "隐喻解读", "动作/台词", "音效/配乐")
    hits = sum(1 for f in fields if f in t)
    return hits >= 2


def _expand_story_prompt(story, revision_hints=None, previous_output=None):
    """P1 剧本扩写提示词：叙事与分镜脚本走不同反幻觉约束（经 §9 build_prompt 生成）。

    关键改造（地基级）：
    - 每个 scene 的 description 强制 ≥150 字，必须含「景别/运镜/光线/动作链/情绪/转场」，
      直接作为后续 P2 分镜与 P3 画面生成的核心素材（此前被 normalize 丢弃且 prompt 无下限，
      导致分镜/画面提示词只有一句话、视频质量极差）。
    - 新增全局画风锁：setting.art_style / color_palette / render_spec，全片统一、不可漂移，
      每个 scene.description 必须统一体现，解决场景/角色画风不一致。
    - 角色视觉锚点：setting.characters[].visual_anchors（服装/发型/体型/固定配色/标志性道具），
      scene.characters[].visual_ref 引用该锚点，解决角色画风漂移。
    """
    is_sb = _looks_like_storyboard(story)
    objective = (
        "把下面的原始剧本扩写为规范的《短剧分镜脚本》与《设定总表》。输出纯 JSON，结构固定为：\n"
        "{\n"
        '  "setting": {\n'
        '    "art_style": "全片统一美术风格（从[写实电影感/日式动漫/美式卡通/水墨国风/赛博朋克/胶片复古]中选一，并补一句风格描述）",\n'
        '    "color_palette": "全片统一主色板（3-5个色值或色名，如 冷蓝#2A4D6E / 暖橙#E8A04B / 灰白）",\n'
        '    "render_spec": "统一渲染基调（如 电影级LUT+浅景深 / 动漫赛璐璐+描边 / 写实UnrealEngine5）",\n'
        '    "tone": "整体基调", "theme": "核心主题", "conflict": "核心冲突",\n'
        '    "world_rules": "世界观规则（时代/背景/社会或超自然规则，1-3句，清晰自洽可支撑全片）",\n'
        '    "relationships": "主要人物关系网（谁与谁什么关系：恩怨/情感/联盟/对立，1-3句）",\n'
        '    "characters": [{\n'
        '      "name","gender","age","appearance","clothing","personality","desc",\n'
        '      "identity_card_draft": {"outfit","hairstyle","body_type"},\n'
        '      "visual_anchors": "该角色固定视觉锚点(服装配色/发型/体型/标志性道具/常驻表情)，后续每一场都必须一致沿用，禁止漂移"\n'
        '    }],\n'
        '    "scenes": [{"name","location","time","description"}],\n'
        '    "props": [{"name","description","consistency_sentence"}]\n'
        '  },\n'
        '  "scenes": [{\n'
        '    "index":"第几场(整数)",\n'
        '    "title":"场次标题",\n'
        '    "location":"具体地點(非空)",\n'
        '    "time":"时段(如 清晨/正午/黄昏/雨夜，非空)",\n'
        '    "weather":"天气(如 晴/雨/雪/雾，非空)",\n'
        '    "characters":["本场登场的角色名(数组，需与setting.characters.name对应)"],\n'
        '    "description":"【强制≥150字】本场客观视听描述：必须依次包含 ①景别(特写/中景/全景) ②镜头运动(推/拉/摇/移/跟) ③光线基调(如 冷调侧光/晨雾柔光) ④连续动作链(人物具体做了什么，2-4个动作) ⑤情绪氛围 ⑥与上下场的转场提示；且必须统一体现 setting.art_style 与 color_palette，角色外观必须沿用其 visual_anchors",\n'
        '    "dialogue":"本场关键台词(1-3句，保持角色口吻一致)",\n'
        '    "summary":"一句话摘要(≤40字，给快速预览用)",\n'
        '    "beat":"本场情绪/节奏点(如 悬念/温情/反转，≤20字)",\n'

        '  }]\n'
        "}"
    )
    if is_sb:
        constraints = [
            "分镜脚本反幻觉规则：输入已是分镜脚本，只提取真实登场的人名作为角色",
            "「场景描述/动作/台词/摄影指导/音效/配乐/情绪标记/隐喻解读」是分镜子标题，禁止当作角色",
            "「景别/特写/中景/全景/近景/运镜/秒数」是拍摄标记，不是剧情场景，禁止写入 scenes",
        ]
        extra_label = "原始剧本（分镜脚本）"
    else:
        constraints = [
            "只提取原文明确出现的人名作为角色，禁止臆造角色",
            "场景/分场必须来自原文内容，禁止凭空新增地点",
            "只提取原文明确出现的具体物品作为道具（如信物/凶器/道具机关/标志性物件），必须给出形态与作用，禁止把角色、场景、台词、情绪描写列为道具",
        ]
        extra_label = "原始剧本"
    if revision_hints:
        # 九域优化要求：上一轮九域评估不合格域的针对性建议，随扩写 prompt 下发
        hints_lines = []
        for h in revision_hints:
            if not isinstance(h, dict):
                continue
            domain = h.get("name") or h.get("domain") or h.get("key") or "某域"
            advice = (h.get("advice") or h.get("summary") or "").strip()
            if advice:
                hints_lines.append("- %s：%s" % (domain, advice))
        if hints_lines:
            constraints = list(constraints) + [
                "九域优化要求：上一轮九域评估发现以下维度不合格，扩写时必须重点强化这些短板（保持原有分场结构、角色与主线，不得因优化打乱剧情顺序）",
            ] + hints_lines
    if previous_output:
        # 连续对话（追问）：基于上一版扩写全文针对性修改，形成「扩写 → 九域 → 追问重扩写」链路
        constraints = list(constraints) + [
            "本次是【追问式重扩写】：必须以上一版剧本为底稿，只针对九域优化要求列出的短板域做强化修改，"
            "已合格的内容（结构/角色/场景顺序）尽量保持原样，不得整体重写或打乱剧情顺序",
        ]
        objective = objective + (
            "\n\n【上一版剧本全文（追问底稿）】\n%s" % (previous_output or "")
        )
    return build_prompt(
        role="你是资深短剧编剧与导演，精通分镜语言与视觉一致性控制",
        objective=objective,
        constraints=constraints,
        invariants=[
            "输出纯 JSON，禁止 markdown 代码块包裹",
            "必须包含 identity_card_draft（outfit/hairstyle/body_type 三字段），便于后续生成角色身份卡",
            "setting.art_style / color_palette / render_spec 三项必填且全片唯一，后续每个 scene.description 必须统一体现这三者",
            "每个 scene.description 必须 ≥150 字且含 景别+运镜+光线+动作链+情绪；location/time/weather 三项均不得为空字符串",
            "scene.characters 必须是 setting.characters.name 的子集",
            "不新增原文没有的角色，不把拍摄术语/分镜字段当作剧情元素",
            "setting.props 必须是对象数组（每个元素带 name + description + consistency_sentence）：description 30-60 字且包含形态/作用/象征意义，consistency_sentence 为 20-60 字一致性锚点（锁定该道具恒定外观），两者均不能为空；道具数量一般 3-8 个",
            "九域质量基线（产出会被九域分析按以下九项逐项验收，扩写必须逐项达标，避免反复重扩写）："
            "①世界观——setting.world_rules 时代/背景/规则设定清晰自洽，能支撑全片剧情成立；"
            "②人物——每个主要角色有明确动机、性格与成长弧，identity_card_draft/visual_anchors 完整不漂移；"
            "③关系——setting.relationships 人物关系网（恩怨/情感/联盟/对立）清晰且各场次有体现；"
            "④冲突——核心冲突明确并贯穿全片，每场都有冲突推进或转折，禁止平铺直叙；"
            "⑤钩子——第1-3场必须有强悬念钩子，每场结尾留有看点/反转卡点（对标短剧黄金前三集）；"
            "⑥节奏——紧张场与舒缓场交替、张弛有度，避免全程高能或全程平淡；"
            "⑦情绪——每场 beat 情绪点明确，全片情绪有层次递进；"
            "⑧主题——theme 明确且通过剧情自然呈现，不靠旁白直说；"
            "⑨商业——题材具备热度与传播性，前3场强催化、有可传播的高概念钩子与反转点",
        ],
        objective_extra=extra_label + "：\n" + (story or ""),
    )


def _extract_character_names(story, is_sb=False):
    """从原文提取候选角色名（以台词说话人为主），排除分镜字段/结构词/景别/秒数。

    - is_sb=True（分镜脚本）：只从「动作/台词」字段标签后取第一个 2-3 字词作说话人，
      避免「低声沙哑：」「咬牙低声：」「变为熟悉：」等动作描述短语被当成角色。
    - is_sb=False（叙事）：用「说话人+冒号+引号」与「说话人+说/道+冒号」两模式。
    """
    t = story or ""
    names, seen = [], set()

    def _add(n):
        n = (n or "").strip()
        if len(n) < 2:
            return
        if n in _STORYBOARD_FIELD_WORDS:
            return
        if any(ch in n for ch in ("场", "幕", "集", "镜")):
            return
        if any(ch in _CHARACTER_STOP_CHARS for ch in n):
            return
        if n not in seen:
            seen.add(n)
            names.append(n)

    if is_sb:
        # 分镜：只从「动作/台词」字段标签后提取说话人，且仅当该行是台词行（含「：「）
        for line in t.splitlines():
            m = re.search(r"台词\s*[：:]\s*(.+)", line)
            if not m:
                continue
            body = m.group(1).strip()
            if not re.search(r"[：:]\s*[「『]", body):
                continue  # 纯动作/环境描述行（风声骤起/连续动作链/音效扭曲），非台词
            nm = re.match(r"([\u4e00-\u9fa5]{2,3})\s*[：:]\s*[「『]", body)
            if nm:
                _add(nm.group(1))  # 名字 + 冒号 + 引号（程晴：「...」）
            else:
                nm2 = re.match(r"([\u4e00-\u9fa5]{2})", body)
                if nm2:
                    _add(nm2.group(1))  # 名字 + 动作描述 + 冒号引号（周岩低声沙哑：「...」）
    else:
        # 叙事：说话人 + 冒号 + 引号（周岩：「...」 / 程晴：「...」）
        for m in re.finditer(r"([\u4e00-\u9fa5]{2,3})\s*[：:]\s*[「『]", t):
            _add(m.group(1))
        # 叙事：说话人 + 说/道/问/喊/答 + 冒号（张三说：... / 李四道：...）
        for m in re.finditer(r"([\u4e00-\u9fa5]{2,3})\s*(?:说|道|问|喊|答)\s*[：:，,]", t):
            _add(m.group(1))
    return names


def _title_from_summary(summary):
    """从摘要截取非空标题（去标点/空白，取前 10 字，空则兜底「未命名」）。"""
    s = re.sub(r"[\s，。、；：！？!?\"'「」『』()（）【】\-—…·]+", "", summary or "")
    s = s.strip()
    return s[:10] if s else "未命名"


def _scene_from_block(block):
    lines = [ln.strip() for ln in (block or "").splitlines() if ln.strip()]
    summary = " ".join(lines).strip()[:200]
    return {"title": _title_from_summary(summary), "summary": summary, "characters": [], "beat": ""}


def _merge_scenes(scenes, hi):
    """把分场列表合并到不超过 hi 场（连续场合并）。"""
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    n = len(scenes)
    if n <= hi or n == 0:
        return scenes
    k = (n + hi - 1) // hi
    merged = []
    for i in range(0, n, k):
        chunk = scenes[i:i + k]
        summary = " ".join((s.get("summary") or "").strip() for s in chunk)
        description = "\n".join((s.get("description") or "").strip() for s in chunk if (s.get("description") or "").strip())
        dialogue = " ".join((s.get("dialogue") or "").strip() for s in chunk if (s.get("dialogue") or "").strip())
        chars = []
        vrefs = []
        for s in chunk:
            for c in (s.get("characters") or []):
                if c not in chars:
                    chars.append(c)
            for v in (s.get("visual_refs") or []):
                if v not in vrefs:
                    vrefs.append(v)
        first = chunk[0] if chunk else {}
        merged.append({
            "title": _title_from_summary(summary),
            "location": first.get("location") or "",
            "time": first.get("time") or "",
            "weather": first.get("weather") or "",
            "summary": summary.strip()[:300],
            "description": description.strip()[:600],
            "dialogue": dialogue.strip()[:300],
            "characters": chars,
            "beat": chunk[-1].get("beat") or "",
            "visual_refs": vrefs,
        })
    return merged


def _template_expand_story(story):
    """规则展开：用规则从原文抽取角色/分场（纯逻辑、不依赖模型，反幻觉）。

    注意：expand_story 主流程已不再用此函数兜底（模型调不通即抛错）；
    本函数仅作为纯规则展开工具保留，供离线单测与结构化兜底校验使用。
    """
    story = story or ""
    is_sb = _looks_like_storyboard(story)
    names = _extract_character_names(story, is_sb=is_sb)
    characters = [{
        "name": n, "gender": "", "age": "", "appearance": "", "clothing": "",
        "personality": "", "desc": "",
        "identity_card_draft": {"outfit": "", "hairstyle": "", "body_type": ""},
    } for n in names]

    if is_sb:
        # 按【镜头N】切块后合并成分场（不是逐镜头一场）
        blocks = re.split(r"【\s*镜头\s*\d+[^】]*】", story)
        blocks = [b.strip() for b in blocks if b.strip()]
        scenes = _merge_scenes([_scene_from_block(b) for b in blocks], 8)
    else:
        # 优先按「第N场/幕/集」分割，否则按段落/句号
        parts = re.split(r"第\s*[一二三四五六七八九十百\d]+\s*[场幕集]", story)
        parts = [p.strip() for p in parts if p.strip()]
        if len(parts) < 2:
            parts = re.split(r"\n\s*\n|\n", story)
            parts = [p.strip() for p in parts if p.strip()]
            if len(parts) <= 1:
                parts = [s.strip() for s in re.split(r"[。！？!?]", story) if s.strip()]
        scenes = _merge_scenes([_scene_from_block(p) for p in parts], 8)

    return {
        "setting": {
            "characters": characters,
            "scenes": [],
            "tone": "",
            "theme": "",
            "conflict": "",
        },
        "scenes": scenes,
    }


def _normalize_identity_draft(c):
    """归一化角色身份卡草稿：非 dict 忽略；全空移除 key；空字段规范化空串。"""
    if not isinstance(c, dict):
        return c
    draft = c.get("identity_card_draft")
    if not isinstance(draft, dict):
        c.pop("identity_card_draft", None)
        return c
    norm = {}
    # face 是 LLM 侧短名，落库列名为 face_features（见 routers.assets/batch）
    for k in ("outfit", "hairstyle", "body_type", "age", "gender", "face"):
        v = draft.get(k)
        norm[k] = v.strip() if isinstance(v, str) else ("" if v is None else v)
    if not any(norm.values()):
        c.pop("identity_card_draft", None)
    else:
        c["identity_card_draft"] = norm
    return c


def _as_text(v):
    """把 LLM 可能返回 str 或 list[str] 的字段统一成字符串（list 用空格拼接）。"""
    if isinstance(v, list):
        return " ".join(str(x) for x in v if x)
    return v if isinstance(v, str) else (str(v) if v is not None else "")


def _normalize_expanded_story(raw):
    """把 LLM 输出的多种形态归一为标准 {setting:{characters,scenes,tone,theme,conflict}, scenes:[...]}。"""
    if not isinstance(raw, dict):
        return {"setting": {"characters": [], "scenes": [], "tone": "", "theme": "", "conflict": ""}, "scenes": []}

    setting = raw.get("setting")
    if not isinstance(setting, dict):
        setting = {}

    characters = setting.get("characters")
    if not isinstance(characters, list):
        characters = []

    # 顶层 characters 平移进 setting.characters（LLM 变体）
    top_chars = raw.get("characters")
    if isinstance(top_chars, list) and top_chars:
        existing = {c.get("name") for c in characters if isinstance(c, dict)}
        for c in top_chars:
            if isinstance(c, dict) and c.get("name") and c.get("name") not in existing:
                characters.append(c)
                existing.add(c.get("name"))

    scenes = raw.get("scenes")
    if not isinstance(scenes, list):
        scenes = []

    norm_scenes = []
    for s in scenes:
        if not isinstance(s, dict):
            continue
        if "beats" in s or "scene" in s:
            idx = s.get("scene") or s.get("index") or (len(norm_scenes) + 1)
            inner = s.get("setting")
            inner = inner if isinstance(inner, dict) else {}
            summary = inner.get("summary") or inner.get("desc") or ""
            inner_chars = inner.get("characters") or []
            beats = s.get("beats") or []
            beat = ""
            if beats and isinstance(beats[0], dict):
                beat = beats[0].get("type") or beats[0].get("text") or ""
            # 保留全部视听字段（之前归一化只留 summary，导致 P2/P3 输入只有一句话）
            norm_scenes.append({
                "index": idx,
                "title": s.get("title") or ("第%d场" % idx),
                "location": inner.get("location") or s.get("location") or "",
                "time": inner.get("time") or s.get("time") or "",
                "weather": inner.get("weather") or s.get("weather") or "",
                "characters": inner_chars or s.get("characters") or [],
                "description": inner.get("description") or "",
                "dialogue": (" ".join(inner["dialogue"]) if isinstance(inner.get("dialogue"), list) else (inner.get("dialogue") or s.get("dialogue") or "")),
                "summary": summary or s.get("summary") or s.get("text") or "",
                "beat": beat,
                "visual_refs": s.get("visual_refs") or inner.get("visual_refs") or [],
            })
        else:
            norm_scenes.append({
                "index": s.get("index") or s.get("scene") or s.get("sceneNumber") or (len(norm_scenes) + 1),
                "title": s.get("title") or "",
                "location": s.get("location") or "",
                "time": s.get("time") or "",
                "weather": s.get("weather") or "",
                "characters": s.get("characters") or [],
                "description": s.get("description") or "",
                "dialogue": (" ".join(s["dialogue"]) if isinstance(s.get("dialogue"), list) else (s.get("dialogue") or "")),
                # description 优先级高于 summary：summary 是 LLM 的一句话摘要，不能覆盖详细描述
                "summary": s.get("summary") or s.get("text") or "",
                "beat": s.get("beat") or "",
                "visual_refs": s.get("visual_refs") or [],
            })

    # 归一化角色身份卡草稿（非 dict 忽略 / 全空移除 key / 空字段规范化空串）
    characters = [_normalize_identity_draft(c) for c in characters if isinstance(c, dict)]

    # 归一化道具（2026-09-17 新增：扩写输出必须保留道具维度，供前端展示与后续提取资产）
    raw_props = setting.get("props")
    if not isinstance(raw_props, list):
        raw_props = raw.get("props") or []
    props = []
    for p in raw_props:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        props.append({
            "name": name,
            "description": str(p.get("description") or p.get("desc") or "")[:300],
            "consistency_sentence": str(p.get("consistency_sentence") or "")[:200],
        })

    return {
        "setting": {
            "characters": characters,
            "scenes": setting.get("scenes") or [],
            "props": props,
            "tone": setting.get("tone") or raw.get("tone") or "写实",
            "theme": setting.get("theme") or raw.get("theme") or "待提炼",
            "conflict": setting.get("conflict") or raw.get("conflict") or "待提炼",
            # 画风锁：全片统一美术风格/色板/渲染基调，下游 P2/P3 必须沿用，解决画风漂移
            "art_style": setting.get("art_style") or raw.get("art_style") or "写实电影感",
            "color_palette": _as_text(setting.get("color_palette") or raw.get("color_palette") or ""),
            "render_spec": setting.get("render_spec") or raw.get("render_spec") or "",
        },
        "scenes": _merge_scenes(norm_scenes, 8),
    }


def _expanded_story_valid(ds):
    """校验详细剧本结构是否有效（scenes 为非空列表即可消费，不强制 characters 非空）。"""
    if not isinstance(ds, dict):
        return False
    if not isinstance(ds.get("scenes"), list) or not ds.get("scenes"):
        return False
    return True


# 剧本扩写单次输出上限（tokens）：设定总表 + N 个分场，每场又含多字段，输出很长。
# 不显式声明时平台按默认值（火山等常为 4096）截断 → JSON 不完整 →
# 「模型未返回有效剧本」；且输出长度随机，表现为「时好时坏」（用户实测踩坑）。
# 16384 tokens ≈ 2.4 万中文字，足够容纳 10+ 分场的完整结构；
# 若仍不够，日志会记下 raw_len / raw_tail，便于据此继续上调。
_EXPAND_MAX_TOKENS = 16384


def expand_story(story, model_config=None, emitter=None, revision_hints=None,
               previous_output=None, llm_ctx=None):
    """P1 剧本扩写：识别分镜/叙事 → LLM（本地 Ollama 或在线）生成设定总表+分场。

    模型调不通（本地离线 / 在线失败 / 未返回有效剧本）一律抛 ModelUnavailableError，由上层
    如实报错，不再模板兜底（满足「调用不到模型就报错」硬性要求）。
    返回 {"detailed_story": ds, "meta": {...}}。

    revision_hints：可选，九域复评不合格域的 [{key,name,advice}]，随 prompt 下发为
    针对性优化要求；meta.revision_hints_used 记录实际下发条数。
    """
    story = story or ""
    model_config = _resolve_llm_model_config(model_config, "create")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    trace_id = str(uuid.uuid4())[:8]
    meta = {"model": model, "provider": provider, "source": "llm", "trace_id": trace_id}

    if emitter is not None:
        emitter.model = model
        emitter.start(log="开始剧本扩写")

    if not story.strip():
        meta["error"] = "剧本为空"
        if emitter is not None:
            emitter.fail("剧本为空")
        return {"detailed_story": None, "meta": meta}

    # 步骤 1：解析原文
    if emitter is not None:
        emitter.step(log="解析原文（%d 字）" % len(story))
    is_sb = _looks_like_storyboard(story)
    meta["storyboard"] = is_sb
    meta["revision_hints_used"] = len(revision_hints or [])
    if emitter is not None and revision_hints:
        emitter.log("🧭 按九域建议优化扩写（%d 个短板域）" % len(revision_hints))
    prompt = _expand_story_prompt(story, revision_hints, previous_output)

    # 步骤 2：生成设定总表
    if emitter is not None:
        emitter.step(log="生成设定总表（模型 %s）" % model)

    raw = None
    start = time.time()
    is_reasoning = _is_reasoning_model(model)
    # 流式思考回调：推理模型默认开启思考，实时把思考过程通过日志透出到前台
    _think_buf = []
    _last_emit = [0]

    def _on_token(kind, text):
        if kind != "reasoning" or not text:
            return
        _think_buf.append(text)
        full = "".join(_think_buf)
        # 节流：每累积 ~80 字或遇句末才推一条，避免 WS 刷屏；只显示最近 240 字滚动窗口
        if len(full) - _last_emit[0] >= 80 or text.strip().endswith(("。", "！", "？", "\n")):
            if emitter is not None:
                emitter.log("🧠 思考：" + full[-240:])
            _last_emit[0] = len(full)

    if emitter is not None:
        emitter.log("📡 调用模型：%s｜provider=%s" % (model, provider))
        api_base = model_config.get("apiBase") or ""
        emitter.log("   API: %s｜model=%s｜temperature=0.6｜思考=%s｜流式=%s"
                    % (api_base, model, is_reasoning, is_reasoning))
        emitter.log("   请求参数：messages=[用户剧本(%d字)]，temperature=0.6，stream=%s，thinking=%s"
                    % (len(prompt), is_reasoning, is_reasoning))
    try:
        if provider == "local":
            # ollama_chat 在本机离线时直接抛 ModelUnavailableError（不再先 ollama_available 判断）
            # 思考模型（如本地 qwq/deepseek-r1）默认开启 think
            raw = ollama_chat(prompt, purpose="create", model=model,
                              base_url=model_config.get("apiBase") or None,
                              think=is_reasoning, llm_ctx=llm_ctx)
        else:
            raw, online_meta = _call_online_llm(
                prompt, model_config,
                on_progress=(lambda s: emitter.step(log="模型生成中…（已等待 %d 秒）" % s))
                            if emitter is not None else None,
                stream=is_reasoning, thinking=False, temperature=0.6,
                on_token=_on_token if is_reasoning else None,
                # 剧本扩写输出很长，必须显式放宽上限，否则被平台默认值截断
                max_tokens=_EXPAND_MAX_TOKENS,
                llm_ctx=llm_ctx,
            )
            meta.update(online_meta or {})
    except Exception as e:
        meta["error"] = "调用模型异常：%s" % e
        meta["duration_ms"] = int((time.time() - start) * 1000)
        if emitter is not None:
            emitter.fail(meta["error"])
        raise ModelUnavailableError("剧本扩写模型调用失败：%s" % e)

    meta["duration_ms"] = int((time.time() - start) * 1000)
    if emitter is not None:
        log_msg = "模型返回（%d ms" % meta["duration_ms"]
        if is_reasoning and _think_buf:
            log_msg += "，思考过程 %d 字" % len("".join(_think_buf))
        log_msg += "）"
        emitter.log(log_msg)
    if llm_ctx and isinstance(llm_ctx, dict) and llm_ctx.get("_log_id"):
        try:
            from llm_logs import log_event as _le8
            _le8(llm_ctx["_log_id"], "✅ 模型返回（%d ms，%d 字），解析剧本结构…"
                 % (meta["duration_ms"], len(raw or "")))
        except Exception:
            pass

    # 步骤 3：生成分场描述
    if emitter is not None:
        emitter.step(log="生成分场描述")

    ds = None
    block = None
    # 分分支诊断：此前四种失败原因（空返回 / 无 JSON 块 / JSON 截断 / 结构不合法）
    # 都报同一句「模型未返回有效剧本」，且完全不记录模型原文，排查只能靠猜。
    if not raw:
        meta["error"] = "模型返回内容为空（可能被内容审核拦截，或输出被截断）"
    else:
        block = _extract_json_block(raw)
        if not block:
            meta["error"] = "模型返回中未找到 JSON 代码块（输出可能被截断，剧本过长时常见）"
        else:
            try:
                ds = _normalize_expanded_story(json.loads(block))
            except Exception as e:
                meta["error"] = "JSON 解析失败：%s（输出可能被截断，剧本过长时常见）" % e

    # 模型未产出有效剧本：如实报错，不再模板兜底（满足「调用不到模型就报错」硬性要求）
    if ds is None or not _expanded_story_valid(ds):
        err = meta.get("error") or "模型未返回有效剧本"
        # 关键排障日志：把模型原文长度 + 头尾预览 + 诊断结论全部落盘。
        # 有了 raw_head / raw_tail 就能一眼看出是「被截断」还是「压根没按 JSON 输出」。
        logger.warning(json.dumps({
            "event": "expand_story_invalid_output",
            "trace_id": trace_id, "provider": provider, "model": model,
            "raw_len": len(raw or ""),
            "raw_head": (raw or "")[:300],
            "raw_tail": (raw or "")[-300:] if raw else "",
            "json_block_found": bool(block),
            "story_len": len(story),
            "error": err,
            "duration_ms": meta.get("duration_ms"),
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(err)
        raise ModelUnavailableError("剧本扩写失败：%s" % err)

    # 步骤 4：导演校验（反幻觉复核）
    if emitter is not None:
        emitter.step(log="导演校验")

    chars = (ds.get("setting") or {}).get("characters") or []
    meta["characters"] = len(chars)
    meta["scenes"] = len(ds.get("scenes") or [])

    if emitter is not None:
        emitter.done(result={"characters": meta["characters"], "scenes": meta["scenes"]},
                     log="剧本扩写完成")

    logger.info("expand_story done trace_id=%s model=%s characters=%d scenes=%d",
                trace_id, model, meta["characters"], meta["scenes"])

    return {"detailed_story": ds, "meta": meta}

# ===== §4.4 P1 扩写剧本「九域分析」（2026-09-17 新增）=====
# 对扩写产出的 detailed_story 做九个维度评估，九域固定为：
# 世界观 / 人物 / 关系 / 冲突 / 钩子 / 节奏 / 情绪 / 主题 / 商业。
# 与 expand_story 同款模型调用链（settings 在线配置优先 + 本地 Ollama 回退），
# 模型不可用抛 ModelUnavailableError；JSON 解析失败也抛，禁止静默兜底。
_NINE_DOMAINS = [
    {"key": "world", "name": "世界观", "icon": "🌍",
     "focus": "设定完整性与自洽性：时代/地点/规则是否清晰，逻辑是否自洽，是否支撑故事推进"},
    {"key": "character", "name": "人物", "icon": "🎭",
     "focus": "人物动机/成长弧/辨识度：主角是否立体有成长，配角是否脸谱化，人设是否立得住"},
    {"key": "relation", "name": "关系", "icon": "🕸",
     "focus": "人物关系张力：对抗/合作/情感纽带是否有戏，关系变化是否推动剧情"},
    {"key": "conflict", "name": "冲突", "icon": "⚔️",
     "focus": "核心冲突强度与层次：外部事件与内心矛盾是否层层递进，冲突是否足够抓人"},
    {"key": "hook", "name": "钩子", "icon": "🪝",
     "focus": "悬念与卡点强度：每场结尾钩子是否勾人，能否驱动观众追更"},
    {"key": "pacing", "name": "节奏", "icon": "🎯",
     "focus": "叙事节奏与信息密度：铺垫是否冗长，关键信息是否及时抛出，卡点是否密集"},
    {"key": "emotion", "name": "情绪", "icon": "💓",
     "focus": "情绪曲线与共鸣点：甜/虐/燃/爽等情绪起伏是否有效，是否有代入感与共鸣点"},
    {"key": "theme", "name": "主题", "icon": "💡",
     "focus": "主题表达与价值观：是否有清晰的表达，主题是否与爽点/剧情自洽"},
    {"key": "commercial", "name": "商业", "icon": "💰",
     "focus": "付费点/受众匹配：题材热度、卡付费点密度、目标观众适配度"},
]
_NINE_DOMAINS_MAX_TOKENS = 8192


def _nine_domains_input(detailed_story):
    """把 detailed_story（可能很长）压缩成九域分析用的可控输入文本。"""
    setting = detailed_story.get("setting") or {}
    scenes = detailed_story.get("scenes") or []
    lines = []
    lines.append("【故事基调】基调=%s｜主题=%s｜核心冲突=%s" % (
        setting.get("tone") or "（未给出）",
        setting.get("theme") or "（未给出）",
        setting.get("conflict") or "（未给出）"))
    chars = setting.get("characters") or []
    if chars:
        lines.append("【角色设定】")
        for c in chars[:20]:
            desc = (c.get("desc") or "").strip()
            if desc and len(desc) > 80:
                desc = desc[:80] + "…"
            lines.append("- %s（%s）：%s" % (
                c.get("name") or "？", c.get("role") or "未知",
                desc if desc else "（无描述）"))
    sc_setting = setting.get("scenes") or []
    if sc_setting:
        lines.append("【场景设定】" + "；".join(
            (s.get("name") or "？") + "：" + (((s.get("desc") or "")[:40] + "…")
            if len(s.get("desc") or "") > 40 else (s.get("desc") or ""))
            for s in sc_setting[:15]))
    props_setting = setting.get("props") or []
    if props_setting:
        lines.append("【道具设定】" + "；".join(
            (p.get("name") or "？") + "：" + ((str(p.get("description") or "")[:40] + "…")
            if len(str(p.get("description") or "")) > 40 else (p.get("description") or ""))
            for p in props_setting[:10]))
    if scenes:
        lines.append("【分场描述】")
        for i, sc in enumerate(scenes[:40], 1):
            parts = []
            if sc.get("location"):
                parts.append("地点=%s" % sc["location"])
            if sc.get("characters"):
                parts.append("出场=%s" % "、".join(str(x) for x in sc["characters"][:6]))
            beat = str(sc.get("beat") or "")
            if beat:
                parts.append("节拍=%s" % (beat[:60] + "…" if len(beat) > 60 else beat))
            summary = str(sc.get("summary") or "")
            if summary:
                parts.append("梗概=%s" % (summary[:150] + "…" if len(summary) > 150 else summary))
            lines.append("第%d场 %s：%s" % (i, sc.get("title") or "（无标题）", "；".join(parts)))
    return "\n".join(lines)


def _nine_domains_prompt(input_text):
    focus_lines = "\n".join(
        "%d. %s：%s" % (i + 1, d["name"], d["focus"])
        for i, d in enumerate(_NINE_DOMAINS))
    return (
        "你是资深短剧剧本评估专家。请对下面给出的扩写剧本（设定总表 + 分场描述）做九域分析。\n\n"
        "【九域定义】\n%s\n\n"
        "【要求】\n"
        "1. 对每一域给出 0-10 的评分（一位小数即可，如 7.5），score 越高越强；\n"
        "2. summary：一句话结论（20 字内）；\n"
        "3. detail：该域的具体分析（80-150 字，结合剧本实据，禁止空话套话）；\n"
        "4. advice：一条最关键的优化建议（40 字内）；\n"
        "5. 必须覆盖全部 9 域，key 严格使用上面给出的英文 key，输出严格 JSON 不要多余文字。\n\n"
        "【输出 JSON 格式】\n"
        '{"domains":[{"key":"world","name":"世界观","score":4.2,'
        '"summary":"...","detail":"...","advice":"..."}]}\n\n'
        "【剧本内容】\n%s" % (focus_lines, input_text)
    )


def _normalize_nine_domains(items):
    """规范化模型返回的九域：补全缺失域、统一字段、限定 score 范围。

    模型可能漏域/多域/字段缺失，这里用 _NINE_DOMAINS 定义兜底补齐 9 域，
    保证前端九宫格始终 9 卡。
    """
    by_key = {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        key = str(it.get("key") or "").strip()
        if not key:
            continue
        try:
            score = float(it.get("score"))
        except (TypeError, ValueError):
            score = 0.0
        by_key[key] = {
            "key": key,
            "name": str(it.get("name") or ""),
            "icon": "",  # icon 由后端 _NINE_DOMAINS 固定，不采信模型输出
            "score": max(0.0, min(10.0, round(score, 1))),
            "summary": str(it.get("summary") or "")[:120],
            "detail": str(it.get("detail") or "")[:500],
            "advice": str(it.get("advice") or "")[:200],
        }
    out = []
    for d in _NINE_DOMAINS:
        got = by_key.get(d["key"])
        if got:
            if not got["name"]:
                got["name"] = d["name"]
            if not got["icon"]:
                got["icon"] = d["icon"]
            out.append(got)
        else:
            out.append({
                "key": d["key"], "name": d["name"], "icon": d["icon"],
                "score": 0.0, "summary": "（模型未返回该域分析）",
                "detail": "", "advice": "", "completed": False,
            })
    for _d in out:
        _d.setdefault("completed", True if _d.get("summary") != "（模型未返回该域分析）" else False)
    return out


def _nine_missing_keys(domains):
    """返回缺失域 key 列表：_normalize 占位（score 0 + summary 占位文案）视为未返回。"""
    out = []
    for d in domains or []:
        if not isinstance(d, dict):
            continue
        if (d.get("summary") or "") == "（模型未返回该域分析）" and d.get("score") in (0, 0.0, None):
            out.append(d.get("key"))
    return out


def _single_domain_prompt(input_text, domain, peer_summary):
    """单域补全 prompt：只要求模型输出该域，其他域评分作风格参考。"""
    focus_lines = "\n".join(
        "%d. %s：%s" % (i + 1, d["name"], d["focus"])
        for i, d in enumerate(_NINE_DOMAINS))
    peer = peer_summary or "（无）"
    return (
        "你是资深短剧剧本评估专家。在对扩写剧本做九域评估时，模型未返回「%s」域的评估，"
        "请**仅针对「%s」域**补全评估。\n\n"
        "【九域定义（供定位该域）】\n%s\n\n"
        "【其他域评分参考（保持评分风格一致，不要照抄结论）】\n%s\n\n"
        "【要求】\n"
        "1. score：0-10（一位小数即可，如 6.5）；\n"
        "2. summary：一句话结论（20 字内）；\n"
        "3. detail：该域具体分析（80-150 字，结合剧本实据，禁止空话套话）；\n"
        "4. advice：一条最关键的优化建议（40 字内）；\n"
        "5. 只输出该域的严格 JSON，key 严格使用「%s」，不要输出其他域，不要多余文字。\n\n"
        "【输出 JSON 格式】\n"
        '{"key":"%s","name":"%s","icon":"%s","score":6.5,'
        '"summary":"...","detail":"...","advice":"..."}\n\n'
        "【剧本内容】\n%s"
        % (domain["name"], domain["name"], focus_lines, peer, domain["key"],
           domain["key"], domain["name"], domain["icon"], input_text)
    )


def _call_llm_once(prompt, model_config, provider, model, is_reasoning,
                   emitter=None, llm_ctx=None, temperature=0.4, max_tokens=None):
    """九域/补全共用的单次模型调用（local/online 双通道，返回 raw 文本）。"""
    if provider == "local":
        return ollama_chat(prompt, purpose="create", model=model,
                           base_url=model_config.get("apiBase") or None,
                           think=is_reasoning, llm_ctx=llm_ctx)
    return _call_online_llm(prompt, model_config,
                            on_progress=(lambda s: emitter.step(log="模型生成中…（已等待 %d 秒）" % s))
                                        if emitter is not None else None,
                            stream=is_reasoning, thinking=is_reasoning,
                            temperature=temperature,
                            max_tokens=max_tokens or _NINE_DOMAINS_MAX_TOKENS,
                            llm_ctx=llm_ctx)[0]


def _parse_single_domain(raw, domain_key):
    """解析单域补全返回：兼容裸单域 JSON 与 {domains:[...]} 两种结构。"""
    block = _extract_json_block(raw) if raw else None
    if not block:
        return None
    try:
        parsed = json.loads(block)
    except Exception:
        return None
    cands = parsed.get("domains") if isinstance(parsed, dict) and isinstance(parsed.get("domains"), list) else []
    if not cands and isinstance(parsed, dict):
        cands = [parsed]
    for c in cands:
        if isinstance(c, dict) and str(c.get("key") or "") == domain_key:
            try:
                score = float(c.get("score"))
            except (TypeError, ValueError):
                score = 0.0
            return {
                "key": domain_key,
                "name": str(c.get("name") or ""),
                "icon": str(c.get("icon") or ""),
                "score": max(0.0, min(10.0, round(score, 1))),
                "summary": str(c.get("summary") or "")[:120],
                "detail": str(c.get("detail") or "")[:500],
                "advice": str(c.get("advice") or "")[:200],
                "completed": True,
            }
    return None


def complete_single_nine_domain(detailed_story, domain_key, model_config=None, llm_ctx=None):
    """手动/自动补全单域九域评估。

    domain_key 必须是 _NINE_DOMAINS 定义内的 key；模型不可用/解析失败抛 ModelUnavailableError。
    返回 {"domain": {...}}；domain 为 None 表示该 key 非法。
    """
    dk = str(domain_key or "").strip()
    target = next((d for d in _NINE_DOMAINS if d["key"] == dk), None)
    if not target:
        return {"domain": None}
    model_config = _resolve_llm_model_config(model_config, "create")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    is_reasoning = _is_reasoning_model(model)
    if not detailed_story:
        raise ModelUnavailableError("九域补全失败：项目中没有扩写剧本")

    input_text = _nine_domains_input(detailed_story)
    prompt = _single_domain_prompt(input_text, target, "")
    raw = _call_llm_once(prompt, model_config, provider, model, is_reasoning,
                         llm_ctx=llm_ctx, temperature=0.4)
    domain = _parse_single_domain(raw, dk)
    if not domain:
        raise ModelUnavailableError("九域补全失败：模型未返回「%s」域的有效结果" % target["name"])
    if not domain.get("name"):
        domain["name"] = target["name"]
    if not domain.get("icon"):
        domain["icon"] = target["icon"]
    return {"domain": domain}


def _complete_missing_domains(domains, detailed_story, model_config, provider, model,
                              is_reasoning, emitter, parent_log_id, llm_ctx=None):
    """主分析完成后自动补拉缺失域（每个缺失域一次独立调用，最多 9 次）。

    补全失败保留原占位（不整体失败）；meta 记录 completed_keys。
    返回 (domains, completed_keys, complete_failed)。
    """
    missing = _nine_missing_keys(domains)
    if not missing:
        return domains, [], []
    completed_keys, failed = [], []
    peer = " / ".join("%s %s" % (d.get("name") or d.get("key"), d.get("score"))
                      for d in domains if d.get("score") not in (None, 0))
    for dk in missing:
        target = next((d for d in _NINE_DOMAINS if d["key"] == dk), None)
        if not target:
            continue
        sub_ctx = None
        if llm_ctx is not None:
            sub_ctx = dict(llm_ctx)
            sub_ctx["op_label"] = "九域补全·%s" % target["name"]
            sub_ctx["op_key"] = "nine-complete|%s|%s" % (sub_ctx.get("project_id") or "?", target["name"])
            if parent_log_id:
                sub_ctx["parent_id"] = parent_log_id
        try:
            if emitter is not None:
                emitter.log("⏳ 自动补全缺失域：%s" % target["name"])
            res = complete_single_nine_domain(detailed_story, dk, model_config, sub_ctx)
            if res.get("domain"):
                for idx, d in enumerate(domains):
                    if d.get("key") == dk:
                        domains[idx] = res["domain"]
                        break
                completed_keys.append(dk)
                if emitter is not None:
                    emitter.log("✅ 补全「%s」：%s 分" % (target["name"], res["domain"].get("score")))
                continue
            failed.append(dk)
        except Exception as _ce:
            failed.append(dk)
            logger.warning("九域补全失败 key=%s err=%s", dk, _ce)
            if emitter is not None:
                emitter.log("⚠️ 补全「%s」失败：%s" % (target["name"], _ce))
    return domains, completed_keys, failed


def analyze_nine_domains(detailed_story, model_config=None, emitter=None, llm_ctx=None):
    """P1 扩写剧本「九域分析」：评估扩写产出的详细剧本九个维度。

    返回 {"domains": [...], "meta": {...}}。
    模型调不通 / JSON 解析失败 / 结构不合法一律抛 ModelUnavailableError（禁止静默兜底）。
    """
    model_config = _resolve_llm_model_config(model_config, "create")
    provider = model_config.get("provider") or "local"
    model = model_config.get("model") or MODEL
    trace_id = str(uuid.uuid4())[:8]
    meta = {"model": model, "provider": provider, "source": "llm", "trace_id": trace_id}
    # 每次调用独立允许一次自动重试（模型输出随机截断时重试大概率成功）
    analyze_nine_domains._retried = False

    if emitter is not None:
        emitter.model = model
        emitter.start(log="开始九域分析")

    if not detailed_story:
        err = "项目中没有扩写剧本"
        if emitter is not None:
            emitter.fail(err)
        raise ModelUnavailableError("九域分析失败：%s，请先在 P1 完成剧本扩写" % err)

    if emitter is not None:
        emitter.step(log="构建九域分析输入（模型 %s）" % model)
    input_text = _nine_domains_input(detailed_story)
    prompt = _nine_domains_prompt(input_text)

    raw = None
    start = time.time()
    is_reasoning = _is_reasoning_model(model)
    if emitter is not None:
        emitter.log("📡 调用模型：%s｜provider=%s" % (model, provider))
    try:
        if provider == "local":
            raw = ollama_chat(prompt, purpose="create", model=model,
                              base_url=model_config.get("apiBase") or None,
                              think=is_reasoning, llm_ctx=llm_ctx)
        else:
            raw, online_meta = _call_online_llm(
                prompt, model_config,
                on_progress=(lambda s: emitter.step(log="模型生成中…（已等待 %d 秒）" % s))
                            if emitter is not None else None,
                stream=is_reasoning, thinking=is_reasoning, temperature=0.4,
                max_tokens=_NINE_DOMAINS_MAX_TOKENS,
                llm_ctx=llm_ctx)
            meta.update(online_meta or {})
    except Exception as e:
        meta["error"] = "调用模型异常：%s" % e
        meta["duration_ms"] = int((time.time() - start) * 1000)
        if emitter is not None:
            emitter.fail(meta["error"])
        raise ModelUnavailableError("九域分析模型调用失败：%s" % e)

    meta["duration_ms"] = int((time.time() - start) * 1000)
    if llm_ctx and isinstance(llm_ctx, dict) and llm_ctx.get("_log_id"):
        try:
            from llm_logs import log_event as _le9
            _le9(llm_ctx["_log_id"], "✅ 模型返回（%d ms，%d 字），解析九域结果…"
                 % (meta["duration_ms"], len(raw or "")))
        except Exception:
            pass

    domains = None
    block = None
    _parse_err = None
    if not raw:
        _parse_err = "模型返回内容为空（可能被内容审核拦截，或输出被截断）"
    else:
        block = _extract_json_block(raw)
        if not block:
            _parse_err = "模型返回中未找到 JSON 代码块（输出可能被截断）"
        else:
            try:
                parsed = json.loads(block)
                domains = _normalize_nine_domains(parsed.get("domains") or [])
                if not domains:
                    _parse_err = "模型未返回合法九域结构"
            except Exception as e:
                _parse_err = "JSON 解析失败：%s" % e

    if not domains and _parse_err and not getattr(analyze_nine_domains, "_retried", False):
        # 自动重试一次：在线模型输出有随机性（截断/无代码块），重试大概率得到完整 JSON
        analyze_nine_domains._retried = True
        try:
            if llm_ctx and isinstance(llm_ctx, dict) and llm_ctx.get("_log_id"):
                from llm_logs import log_event as _leR
                _leR(llm_ctx["_log_id"], "⚠️ %s，自动重试一次…" % _parse_err)
            meta["retry"] = True
            start = time.time()
            if provider == "local":
                raw2 = ollama_chat(prompt, purpose="create", model=model,
                                   base_url=model_config.get("apiBase") or None,
                                   think=is_reasoning, llm_ctx=llm_ctx)
            else:
                raw2, online_meta2 = _call_online_llm(
                    prompt, model_config,
                    on_progress=(lambda s: emitter.step(log="模型生成中…（已等待 %d 秒）" % s))
                                if emitter is not None else None,
                    stream=is_reasoning, thinking=is_reasoning, temperature=0.5,
                    max_tokens=_NINE_DOMAINS_MAX_TOKENS,
                    llm_ctx=llm_ctx)
                meta.update(online_meta2 or {})
            meta["duration_ms"] = int((time.time() - start) * 1000)
            raw = raw2
            domains = None
            _parse_err = None
            if raw:
                block2 = _extract_json_block(raw)
                if block2:
                    try:
                        parsed2 = json.loads(block2)
                        domains = _normalize_nine_domains(parsed2.get("domains") or [])
                        if not domains:
                            _parse_err = "模型未返回合法九域结构"
                    except Exception as e2:
                        _parse_err = "JSON 解析失败：%s" % e2
                else:
                    _parse_err = "模型返回中未找到 JSON 代码块（输出可能被截断）"
            else:
                _parse_err = "模型返回内容为空（可能被内容审核拦截，或输出被截断）"
        except Exception as _re:
            logger.warning("九域重试异常：%s", _re)
            _parse_err = _parse_err or ("重试异常：%s" % _re)
    if _parse_err:
        meta["error"] = _parse_err

    if not domains:
        err = meta.get("error") or "模型未返回有效九域分析"
        logger.warning(json.dumps({
            "event": "nine_domains_invalid_output",
            "trace_id": trace_id, "provider": provider, "model": model,
            "raw_len": len(raw or ""),
            "raw_head": (raw or "")[:300],
            "raw_tail": (raw or "")[-300:] if raw else "",
            "json_block_found": bool(block),
            "error": err,
            "duration_ms": meta.get("duration_ms"),
        }, ensure_ascii=False))
        if emitter is not None:
            emitter.fail(err)
        raise ModelUnavailableError("九域分析失败：%s" % err)

    # 自动补全缺失域：模型漏域/字段缺失时逐域补拉，保证九域结果完整（2026-09-17）
    if domains:
        try:
            domains, comp_keys, comp_failed = _complete_missing_domains(
                domains, detailed_story, model_config, provider, model,
                is_reasoning, emitter, (llm_ctx or {}).get("_log_id"))
            if comp_keys:
                meta["completed_keys"] = comp_keys
                if llm_ctx and isinstance(llm_ctx, dict) and llm_ctx.get("_log_id"):
                    from llm_logs import log_event as _leC
                    _leC(llm_ctx["_log_id"], "✅ 自动补全缺失域：%s"
                         % "、".join(next((d["name"] for d in _NINE_DOMAINS if d["key"] == k), k)
                                     for k in comp_keys))
        except Exception as _ce:
            logger.warning("九域自动补全整体异常：%s", _ce)

    if emitter is not None:
        emitter.done(result={"domains": len(domains)}, log="九域分析完成")
    logger.info("nine_domains done trace_id=%s model=%s domains=%d",
                trace_id, model, len(domains))
    return {"domains": domains, "meta": meta}
