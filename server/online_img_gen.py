# -*- coding: utf-8 -*-
"""在线图像生成分发层：适配国内主流平台 API。

支持平台：
  - 火山引擎（豆包Seedream）：OpenAI 兼容格式
  - 阿里云百炼（通义万相）：自有异步格式（DashScope）
  - 腾讯混元：走代理/兼容端点
  - 硅基流动：OpenAI 兼容格式
  - OpenAI 兼容（通用）：任意兼容端点
"""

import json
import time
import urllib.request
import urllib.error
import logging

logger = logging.getLogger("ai_local.online_img")

ONLINE_IMAGE_PROVIDERS = {
    "volcano": {
        "name": "火山引擎（豆包Seedream）",
        "endpoint": "https://ark.cn-beijing.volces.com/api/v3/images/generations",
        "format": "openai",
        "note": "需在火山引擎控制台开通豆包Seedream模型服务，获取API Key",
    },
    "dashscope": {
        "name": "阿里云百炼（通义万相）",
        "endpoint": "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis",
        "format": "dashscope",
        "note": "需在阿里云百炼平台开通通义万相服务，获取API Key",
    },
    "hunyuan": {
        "name": "腾讯混元",
        "endpoint": "https://hunyuan.tencentcloudapi.com/",
        "format": "hunyuan",
        "note": "需在腾讯云开通混元大模型服务。推荐通过硅基流动等代理接入，或自行部署API签名代理",
    },
    "siliconflow": {
        "name": "硅基流动",
        "endpoint": "https://api.siliconflow.cn/v1/images/generations",
        "format": "openai",
        "note": "从 https://cloud.siliconflow.cn 获取API Key，支持FLUX/SD等模型",
    },
    "openai": {
        "name": "OpenAI 兼容（通用）",
        "endpoint": "",
        "format": "openai",
        "note": "任意兼容 OpenAI Images API 格式的端点，用户自行填写 API 地址和模型名",
    },
}


def _safe_body(data, limit=4000):
    """请求体/响应体安全转字符串（data 可能是 bytes）。"""
    try:
        if isinstance(data, bytes):
            return data.decode("utf-8", "ignore")[:limit]
        return str(data)[:limit]
    except Exception:
        return ""


def _http_post_json(url, data, timeout, headers=None, max_retries=3, base_delay=2):
    """指数退避 HTTP POST（从 ai_local 复用模式）。

    统一留痕（铁律：所有调用模型的操作必须打印详细日志）：
    在 HTTP 层记录每次模型调用的请求体、响应体、耗时与失败原因。
    放在底层是为了「一次覆盖火山/百炼/混元等所有 provider」，
    避免新增 provider 时漏记日志（此前失败完全不进日志，排障只能靠
    重复调用试错，浪费用户额度）。
    """
    last_err = None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    _t0 = time.time()
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, data=data, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8")
            logger.info(json.dumps({
                "event": "online_img_http_ok",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "request": _safe_body(data),
                "response": raw[:4000],
            }, ensure_ascii=False))
            return raw
        except Exception as e:
            last_err = e
            _detail = (_fmt_http_error(e, "模型接口返回错误")
                       if isinstance(e, urllib.error.HTTPError) else str(e)[:800])
            logger.error(json.dumps({
                "event": "online_img_http_error",
                "url": url, "attempt": attempt + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "exc_type": type(e).__name__,
                "http_code": getattr(e, "code", None),
                "error": _detail,
                "request": _safe_body(data),
            }, ensure_ascii=False))
            if attempt < max_retries - 1:
                time.sleep(base_delay * (2 ** attempt))
    raise last_err


def _http_get_json(url, timeout, headers=None, max_retries=2, base_delay=1):
    """指数退避 HTTP GET，用于拉取模型列表等幂等接口。"""
    last_err = None
    req_headers = {}
    if headers:
        req_headers.update(headers)
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers=req_headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8")
        except Exception as e:
            last_err = e
            if attempt < max_retries - 1:
                time.sleep(base_delay * (2 ** attempt))
    raise last_err


# 各平台在线图像模型默认推荐列表（远程拉取失败时作为兜底，保证下拉框可用）
_ONLINE_IMG_MODEL_FALLBACKS = {
    "volcano": [
        "doubao-seedream-5-0-pro-260628",
        "doubao-seedream-5-0-260128",
    ],
    "siliconflow": [
        "black-forest-labs/FLUX.1-schnell",
        "black-forest-labs/FLUX.1-dev",
        "stabilityai/stable-diffusion-3-medium",
    ],
    "dashscope": [
        "wanx-v1",
    ],
    "hunyuan": [
        "hunyuan-image",
    ],
    "openai": [
        "dall-e-3",
        "dall-e-2",
    ],
}


def get_online_img_models(provider, api_base, api_key):
    """获取指定在线图像平台的可用模型列表。

    优先调用平台的 /models 接口；失败或平台不支持时返回推荐默认列表。
    返回：{ "models": [...], "source": "remote"|"fallback", "note": str|None }
    """
    api_base = (api_base or "").strip().rstrip("/")
    api_key = (api_key or "").strip()
    fallback = list(_ONLINE_IMG_MODEL_FALLBACKS.get(provider, []))

    if not api_base or not api_key:
        return {"models": fallback, "source": "fallback", "note": "请填写 API 地址与 Key 后刷新"}

    url = ""
    try:
        headers = {"Authorization": "Bearer " + api_key}
        if provider in ("volcano", "siliconflow", "openai"):
            # 用户可能把完整生成端点（.../images/generations）填在 API 地址里，
            # 拉取模型列表前需先回退到 /v1 或 /api/v3 前缀。
            base = api_base.rstrip("/")
            # 用户可能把完整生成端点填在 API 地址里（图像 .../images/generations、
            # 火山视频 .../contents/generations/tasks）；只剥离图像后缀会拼出
            # .../generations/tasks/models 这类不存在的 URL → 404，列表永远拉取失败。
            for suffix in ("/images/generations", "/contents/generations/tasks",
                           "/contents/generations", "/chat/completions"):
                if base.endswith(suffix):
                    base = base[: -len(suffix)]
                    break
            url = base + "/models"
            raw = _http_get_json(url, timeout=20, headers=headers)
            data = json.loads(raw)
            models = [m.get("id") for m in data.get("data", []) if m.get("id")]
            if provider == "siliconflow":
                # 硅基流动模型很多，优先保留与图像相关的常见模型
                image_keys = ("image", "flux", "sdxl", "stable-diffusion", "midjourney", "kandinsky")
                image_models = [m for m in models if any(k in m.lower() for k in image_keys)]
                if image_models:
                    models = image_models
            if not models:
                return {"models": fallback, "source": "fallback", "note": "平台返回模型列表为空"}
            return {"models": models, "source": "remote", "note": None}
        # 百炼/混元暂无公开列表接口，直接返回兜底
        return {"models": fallback, "source": "fallback", "note": "该平台暂不支持自动拉取模型列表"}
    except Exception as e:
        msg = ""
        if isinstance(e, urllib.error.HTTPError):
            msg = _fmt_http_error(e, "拉取模型列表失败")
        else:
            msg = str(e)[:300]
        logger.warning("get_online_img_models failed provider=%s url=%s err=%s", provider, url, e)
        return {"models": fallback, "source": "fallback", "note": msg}


def _fmt_http_error(e, prefix):
    """把 urllib HTTPError 的响应体也带出来（火山等平台会在 body 里给原因）。"""
    detail = ""
    try:
        detail = e.read().decode("utf-8", "ignore")
    except Exception:
        detail = ""
    if not detail:
        detail = getattr(e, "reason", "") or ""
    return "%s(%s): %s" % (prefix, getattr(e, "code", "?"), detail[:600])


def _log_model_call(event, provider, model, level="info", endpoint=None,
                    request_body=None, response=None, error=None, duration_ms=None,
                    logger_obj=None, extra=None):
    """统一记录模型调用日志：request / response / error 全链路留痕。

    铁律（用户明确要求）：任何调用模型的操作都必须打印详细日志，
    禁止只记请求不记响应、禁止失败只 return 不打日志——否则排障时
    只能靠猜、只能靠重复调用浪费额度。

    输出：结构化 JSON 单行，落在后端日志（manju_backend.log）的
    ai_local.online_img logger 下，可用 `online_img_` 前缀检索。
    """
    lg = logger_obj or logger
    payload = {
        "event": event,
        "provider": provider,
        "model": model,
        "duration_ms": duration_ms,
    }
    if endpoint:
        payload["endpoint"] = endpoint
    if request_body is not None:
        # prompt 是排障关键，完整记录；其余字段记键名 + 关键值
        payload["request"] = {
            "prompt": (request_body.get("prompt") or "")[:4000],
            "negative_prompt": (request_body.get("negative_prompt") or "")[:1000],
            "size": request_body.get("size"),
            "n": request_body.get("n"),
            "other_keys": [k for k in request_body
                           if k not in ("prompt", "negative_prompt", "size", "n")],
        }
    if response is not None:
        imgs = response.get("images") or []
        payload["response"] = {
            "image_count": len(imgs),
            "first_url": (imgs[0].get("url") or "")[:200] if imgs else "",
            "raw_keys": list(response.keys()),
        }
    if error:
        payload["error"] = str(error)[:1500]
    if extra:
        payload["extra"] = extra
    line = json.dumps(payload, ensure_ascii=False)
    if level == "error":
        lg.error(line)
    elif level == "warning":
        lg.warning(line)
    else:
        lg.info(line)
    return line


def _gen_openai(provider_cfg, user_cfg, prompt, negative, width, height, count, seed,
                extra=None, image=None):
    """OpenAI 兼容格式（火山/硅基/通用）。

    extra: 可选扩展参数（来自前端在线生成表单），例如：
        size_preset  火山尺寸预设（"1K"/"2K"/"4K"），优先级高于 width/height 换算
        watermark    是否加水印（火山 true/false）
        guidance_scale / strength / etc. 透传给各平台
    """
    extra = extra or {}
    # OpenAI 原生 images/generations 不支持 image 输入（需走 images/edits 多部件），暂未适配。
    # 在 endpoint 检查之前拦截，避免误报「未配置 API 地址」。
    if image and user_cfg["provider"] == "openai":
        return None, {"error": "OpenAI 原生 images/generations 不支持图生图（img2img）；请改用支持 img2img 的兼容端点（火山 Seedream / 硅基流动 FLUX）"}
    endpoint = provider_cfg["endpoint"]
    if not endpoint:
        endpoint = user_cfg["apiBase"]
    if not endpoint:
        return None, {"error": "未配置 API 地址"}
    if not endpoint.rstrip("/").endswith("/images/generations"):
        endpoint = endpoint.rstrip("/") + "/images/generations"

    api_key = user_cfg["apiKey"]
    model = user_cfg["model"]
    if not model:
        return None, {"error": "未配置模型名"}

    # 火山 Seedream 仅接受 "2K"/"3K"/"4K" 尺寸预设；像素尺寸必须 >= 3686400。
    # 为保证可用性：火山没选预设/选了非法预设（如旧前端残留的 "1K"）时强制回退 "2K"，
    # 其他平台按 WxH 输出。
    if user_cfg["provider"] == "volcano":
        preset = extra.get("size_preset")
        size = preset if preset in ("2K", "3K", "4K") else "2K"
    else:
        size = extra.get("size_preset") or ("%dx%d" % (width, height))

    body = {
        "model": model,
        "prompt": prompt,
        "n": min(count, 4),
        "size": size,
        "response_format": "url",
    }
    if negative:
        body["negative_prompt"] = negative
    if seed is not None and seed >= 0:
        body["seed"] = seed

    # 火山/通用可选参数透传（仅在有值时下发，避免平台不支持的字段报错）
    for k in ("watermark", "guidance_scale", "strength"):
        if k in extra and extra[k] not in (None, ""):
            body[k] = extra[k]

    # 火山方舟 Seedream 规范字段（2026-09-17 按官方《图片生成（Seedream 系列模型）》修正）：
    #  - 图生图 = 请求体带 image 字段即可；官方文档无 generate_type / strength 参数，
    #    旧实现多发这两个字段属于「平台不认识的非法参数」，是图生图失败的隐患；
    #  - seed / guidance_scale 仅 doubao-seedream-3.0-t2i 与 seededit-3.0-i2i 支持，
    #    4.0 / 4.5 / 5.0 下发会被拒（文档明确写「仅 3.0-t2i」）；
    #  - watermark 官方默认 true（加「AI生成」水印），参考图要继续作为下游图生图输入，故默认关闭。
    if user_cfg["provider"] == "volcano":
        if "sequential_image_generation" not in body and "sequential_image_generation" not in extra:
            body["sequential_image_generation"] = "disabled"
        if "stream" not in body and "stream" not in extra:
            body["stream"] = False
        if "watermark" not in body:
            body["watermark"] = False
        _m = (model or "").lower()
        # 非 3.0 系列：清理官方不支持的字段（保留语义由提示词承担，见 reference_set 图生图提示词）
        if "3-0-t2i" not in _m and "seededit" not in _m:
            body.pop("seed", None)
            body.pop("guidance_scale", None)
        body.pop("strength", None)

    # img2img（图生图）：传入源图即进入图像编辑模式（官方：带 image 字段即可）
    if image:
        if user_cfg["provider"] == "openai" and not user_cfg["apiBase"]:
            # OpenAI 原生 images/generations 不支持 image 输入，需走 images/edits（多部件），暂未适配
            return None, {"error": "OpenAI 原生 images/generations 不支持图生图（img2img）；请改用支持 img2img 的兼容端点（火山 Seedream / 硅基流动 FLUX）"}
        body["image"] = image
        # 硅基流动 / 通用 OpenAI 兼容端点：直接带 image 字段（FLUX 等支持 img2img）

    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    }
    _log_model_call("online_img_request", user_cfg["provider"], model,
                    endpoint=endpoint, request_body=body)

    start = time.time()
    try:
        raw = _http_post_json(endpoint, data, timeout=120, headers=headers)
        resp = json.loads(raw)
    except urllib.error.HTTPError as e:
        _dur = int((time.time() - start) * 1000)
        msg = _fmt_http_error(e, "%s返回错误" % user_cfg["provider"])
        # 火山「安全体验模式」额度耗尽时，给出可操作的提示
        if "SafeExperienceMode" in msg or "SetLimitExceeded" in msg:
            msg += "（账户已触发该模型的「安全体验模式」推理额度上限，模型被暂停。请到火山方舟控制台「模型激活」页调整或关闭「安全体验模式」后重试）"
        # 失败必须落日志（此前只 return 不打日志，导致排障只能靠重复调用试错）
        _log_model_call("online_img_failed", user_cfg["provider"], model, level="error",
                        endpoint=endpoint, request_body=body, error=msg, duration_ms=_dur,
                        extra={"http_code": getattr(e, "code", None)})
        return None, {
            "error": msg,
            "duration_ms": _dur,
        }
    except Exception as e:
        _dur = int((time.time() - start) * 1000)
        msg = "调用API失败: %s" % str(e)[:300]
        _log_model_call("online_img_failed", user_cfg["provider"], model, level="error",
                        endpoint=endpoint, request_body=body, error=msg, duration_ms=_dur,
                        extra={"exc_type": type(e).__name__})
        return None, {
            "error": msg,
            "duration_ms": _dur,
        }

    elapsed_ms = int((time.time() - start) * 1000)
    images = []
    for item in (resp.get("data") or []):
        img = {"url": item.get("url") or "", "width": width, "height": height}
        if item.get("revised_prompt"):
            img["revised_prompt"] = item["revised_prompt"]
        if item.get("seed") is not None:
            img["seed"] = item["seed"]
        images.append(img)

    _result = {"images": images, "elapsed_ms": elapsed_ms,
               "provider": user_cfg["provider"], "model": model}
    # 成功同样留痕（此前成功路径无任何日志，无法判断到底是没调用还是调用后无图）
    _log_model_call("online_img_ok", user_cfg["provider"], model,
                    endpoint=endpoint, response=_result, duration_ms=elapsed_ms,
                    extra={"raw_data_len": len(resp.get("data") or [])})
    return _result, None


def _dashscope_poll_task(task_url, api_key, max_wait=180):
    """轮询百炼异步任务结果。"""
    deadline = time.time() + max_wait
    headers = {"Authorization": "Bearer " + api_key}
    while time.time() < deadline:
        try:
            req = urllib.request.Request(task_url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                resp = json.loads(r.read().decode("utf-8"))
            output = resp.get("output") or {}
            status = output.get("task_status") or resp.get("status") or ""
            if status in ("SUCCEEDED", "FAILED", "CANCELED"):
                return resp
            time.sleep(2)
        except Exception:
            time.sleep(3)
    return None


def _gen_dashscope(provider_cfg, user_cfg, prompt, negative, width, height, count, seed, extra=None, image=None):
    """阿里云百炼（通义万相）。"""
    api_key = user_cfg["apiKey"]
    model = user_cfg["model"] or "wanx-v1"

    if image:
        # 通义万相图像编辑（image2image）：独立端点 + input.image
        endpoint = "https://dashscope.aliyuncs.com/api/v1/services/aigc/image2image/image-synthesis"
        body = {
            "model": model,
            "input": {"prompt": prompt, "image": image, "negative_prompt": negative or ""},
            "parameters": {"size": "%d*%d" % (width, height), "n": min(count, 4)},
        }
        if seed is not None and seed >= 0:
            body["parameters"]["seed"] = seed
        if extra.get("strength") not in (None, ""):
            body["parameters"]["strength"] = extra["strength"]
    else:
        endpoint = user_cfg["apiBase"] or "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"
        body = {
            "model": model,
            "input": {"prompt": prompt, "negative_prompt": negative or ""},
            "parameters": {"size": "%d*%d" % (width, height), "n": min(count, 4)},
        }
        if seed is not None and seed >= 0:
            body["parameters"]["seed"] = seed

    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
        "X-DashScope-Async": "enable",
    }

    start = time.time()
    try:
        raw = _http_post_json(endpoint, data, timeout=120, headers=headers)
        resp = json.loads(raw)
    except urllib.error.HTTPError as e:
        return None, {
            "error": "阿里云百炼返回错误" + _fmt_http_error(e, ""),
            "duration_ms": int((time.time() - start) * 1000),
        }

    elapsed_ms = int((time.time() - start) * 1000)

    output = resp.get("output") or {}
    task_id = output.get("task_id") or ""

    if task_id:
        poll_url = endpoint.replace("/image-synthesis", "/tasks/" + task_id)
        task_resp = _dashscope_poll_task(poll_url, api_key)
        if task_resp:
            output = task_resp.get("output") or {}

    results = output.get("results") or (resp.get("output") or {}).get("results") or []

    images = []
    for item in results:
        images.append({"url": item.get("url") or "", "width": width, "height": height})

    if not images and output.get("task_status") == "FAILED":
        return None, {
            "error": "通义万相任务失败: %s" % (output.get("message", "未知错误")),
            "duration_ms": elapsed_ms,
        }

    return {"images": images, "elapsed_ms": elapsed_ms,
            "provider": user_cfg["provider"], "model": model, "task_id": task_id}, None


def _gen_hunyuan(provider_cfg, user_cfg, prompt, negative, width, height, count, seed, extra=None, image=None):
    """腾讯混元（走代理/兼容端点）。"""
    if image:
        # 腾讯混元图像编辑需 multipart / 专属端点，当前未适配，诚实降级
        return None, {"error": "腾讯混元暂不支持在线图生图（img2img），请改用本地 ComfyUI 或火山 / 硅基流动 / 阿里通义万相平台"}
    endpoint = user_cfg["apiBase"]
    if not endpoint:
        return None, {"error": "混元需要配置API地址。推荐通过硅基流动等代理接入"}

    api_key = user_cfg["apiKey"]
    model = user_cfg["model"] or "hunyuan-image"

    body = {
        "model": model,
        "prompt": prompt,
        "n": min(count, 4),
        "size": "%dx%d" % (width, height),
    }
    if negative:
        body["negative_prompt"] = negative
    if seed is not None and seed >= 0:
        body["seed"] = seed

    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    }

    start = time.time()
    try:
        raw = _http_post_json(endpoint, data, timeout=120, headers=headers)
        resp = json.loads(raw)
    except urllib.error.HTTPError as e:
        return None, {
            "error": "腾讯混元返回错误" + _fmt_http_error(e, ""),
            "duration_ms": int((time.time() - start) * 1000),
            "duration_ms": int((time.time() - start) * 1000),
        }

    elapsed_ms = int((time.time() - start) * 1000)
    images = []
    for item in (resp.get("data") or []):
        images.append({"url": item.get("url") or "", "width": width, "height": height})

    return {"images": images, "elapsed_ms": elapsed_ms,
            "provider": user_cfg["provider"], "model": model}, None


_GENERATORS = {
    "openai": _gen_openai,
    "dashscope": _gen_dashscope,
    "hunyuan": _gen_hunyuan,
}


def online_generate_image(params):
    """在线图像生成统一入口。

    :param params: {
        provider, apiBase?, apiKey?, model?,
        prompt, negative?, width?, height?, count?, seed?
    }
    :return: (result_dict | None, error_dict | None)
    """
    provider_key = params.get("provider") or "openai"
    provider_cfg = ONLINE_IMAGE_PROVIDERS.get(provider_key, ONLINE_IMAGE_PROVIDERS["openai"])

    user_cfg = {
        "provider": provider_key,
        "apiBase": (params.get("apiBase") or provider_cfg.get("endpoint", "")).strip(),
        "apiKey": (params.get("apiKey") or "").strip(),
        "model": (params.get("model") or "").strip(),
    }

    prompt = (params.get("prompt") or "").strip()
    if not prompt:
        return None, {"error": "提示词不能为空"}

    negative = (params.get("negative") or "").strip()
    width = params.get("width") or 1024
    height = params.get("height") or 1024
    count = max(1, min(params.get("count") or 1, 4))
    seed_val = params.get("seed")
    seed = int(seed_val) if seed_val is not None and seed_val >= 0 else -1

    fmt = provider_cfg.get("format", "openai")
    gen_fn = _GENERATORS.get(fmt, _gen_openai)

    extra = params.get("extra") or {}
    # img2img 源图：base64 data URL 或 http(s) URL（由调用方从上传文件转换）
    image = params.get("image")

    return gen_fn(provider_cfg, user_cfg, prompt, negative, width, height, count, seed, extra, image)


def get_img_online_config():
    """从 settings 读取 img.online 配置。"""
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
                img = val.get("img", {}) if isinstance(val, dict) else {}
                online = img.get("online", {}) if isinstance(img, dict) else {}
                return {
                    "provider": (online.get("provider") or "siliconflow").strip(),
                    "apiBase": (online.get("baseUrl") or online.get("apiBase") or "").strip(),
                    "apiKey": (online.get("apiKey") or online.get("api_key") or "").strip(),
                    "model": (online.get("model") or "").strip(),
                }
        finally:
            conn.close()
    except Exception:
        pass
    return {"provider": "openai", "apiBase": "", "apiKey": "", "model": ""}