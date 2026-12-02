# -*- coding: utf-8 -*-
"""图生图·提示词反推（two-stage 在线）。

【两阶段】
  阶段1（视觉反推）：在线多模态视觉模型读取参考图，输出详细画面第一版提示词
                     （prompt / negative / subject / composition / style / tags 初稿）。
  阶段2（文本润色）：在线文本创作模型读取阶段1 结果，润色出最终出图友好提示词。

【配置来源】设置页在线模型：
  - 阶段1 视觉模型 = modelSettings.img.online.visionModel（视觉理解模型框），
                     其次 create.online.visionModel；必须是能看图的多模态模型
  - 阶段2 文本模型 = modelSettings.create.online.model（创作文本模型）
  - apiKey / baseUrl = create.online 优先（与 chat_stream 的 ark_key/ark_url 同源），缺失回退 img.online
  - 【铁律】绝不把图像生成模型（img.online.model，如 doubao-seedream-*）当对话模型

【落库】每次反推无论是否采用都写 reverse_prompts，供历史预览与一键引用。
【日志】底层 creative.llm.http_post_json 已统一记录 request/response/error/duration_ms。
【铁律】CLOSE-02 禁止静默吞异常：阶段1 失败显式 raise（带原始错误）；
       阶段2 失败不阻塞，回退阶段1 结果并标记 polish_failed（打 ERROR 日志）。
"""
import os
import re
import json
import base64
import logging

from common import ApiError
from creative.llm import online_llm, chat, chat_stream, last_error
from db import get_conn, insert_row, fetch_all, fetch_one, uid

logger = logging.getLogger("reverse_prompt")

# 项目根（server 的父目录）/outputs/reverse —— 与 routers.py 的 _OUTPUTS 同根
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUTS = os.path.join(_ROOT, "outputs")
REVERSE_DIR = os.path.join(OUTPUTS, "reverse")

_MIME = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"RIFF": "image/webp",
    b"GIF8": "image/gif",
}
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


def _load_online_cfg():
    """读取反推所需的在线配置：{api_key, model, base_url, vision_model, create_model}。

    【2026-09-12 修复·反推误用图像生成模型导致平台 400「未知错误」】
    旧实现优先取「在线图像生成」账号（img.online）的 model 当对话模型，但
    img.online.model 是**图像生成模型**（如 doubao-seedream-4-5-251128），
    拿去调 /chat/completions 必被平台拒绝：HTTP 400 does not support this api。
    正确来源：
      - 阶段2 文本模型 = create.online.model（创作文本模型，如 deepseek-*）
      - 阶段1 视觉模型 = img.online.visionModel / create.online.visionModel（视觉理解模型框）
      - apiKey/baseUrl = create.online 优先（与 chat_stream 的 ark_key/ark_url 同源），
                         缺失再回退 img.online（同一方舟账号时可用）
    **任何情况下都不得把图像生成模型的 model 当对话模型使用。**
    """
    try:
        from db import get_setting
        conn = get_conn()
        try:
            ms = get_setting(conn, "modelSettings") or {}
        finally:
            conn.close()
    except Exception:
        ms = {}
        logger.warning("[reverse] read modelSettings failed")

    img_onl = ((ms.get("img") or {}).get("online") or {})
    cre_onl = ((ms.get("create") or {}).get("online") or {})

    # 对话账号：与 chat_stream 一致，优先 create.online，缺失回退 img.online
    api_key = (cre_onl.get("apiKey") or "").strip() or (img_onl.get("apiKey") or "").strip()
    base_url = (cre_onl.get("baseUrl") or "").strip() or (img_onl.get("baseUrl") or "").strip()
    # 阶段2 文本模型：只认创作文本模型，绝不取图像生成账号的 model
    model = (cre_onl.get("model") or "").strip()
    # 阶段1 视觉模型：视觉理解模型框（img 优先，其次 create）
    vision_model = (img_onl.get("visionModel") or cre_onl.get("visionModel") or "").strip()

    # 兼容 creative.llm.online_llm() 的默认返回值（当 settings 读不到时兜底）
    if not api_key:
        api_key, _m, _b = online_llm()
        if not model:
            model = _m
        if not base_url:
            base_url = _b
    return {"api_key": api_key, "model": model, "base_url": base_url,
            "vision_model": vision_model, "create_model": model}


def list_reverse_models():
    """返回反推两阶段可用模型列表（来自图像生成在线账号）。

    返回：{
        "vision_models": [...],   # 阶段1 视觉理解
        "text_models":   [...],   # 阶段2 文本润色
        "all_models":    [...],   # 原始全量
        "source": "remote"|"fallback",
        "note": str|None,
        "vision_default": str|None,  # 当前配置的视觉模型
        "text_default":   str|None,  # 当前配置的文本模型
    }
    """
    cfg = _load_online_cfg()
    if not cfg["api_key"]:
        return {
            "vision_models": [], "text_models": [], "all_models": [],
            "source": "none", "note": "未配置在线模型 Key",
            "vision_default": cfg["vision_model"] or None,
            "text_default": cfg["model"] or None,
        }

    provider = cfg["base_url"].split("//")[-1].split(".")[0] if cfg["base_url"] else ""
    # 复用 ai_local 的模型列表：视觉模型 + 文本模型
    from ai_local import get_online_vision_models, get_online_llm_models, _looks_like_non_text_model
    vision_res = get_online_vision_models(provider, cfg["base_url"], cfg["api_key"])
    text_res = get_online_llm_models(provider, cfg["base_url"], cfg["api_key"])

    # 若当前配置的 vision_model/text_model 不在列表里，仍追加显示（用户可能手动填写）；
    # 但**绝不允许**把图像/视频等非对话模型塞进列表，否则用户选中即 400。
    vision_models = list(vision_res.get("models", []))
    text_models = list(text_res.get("models", []))
    if cfg["vision_model"] and cfg["vision_model"] not in vision_models \
            and not _looks_like_non_text_model(cfg["vision_model"]):
        vision_models.insert(0, cfg["vision_model"])
    if cfg["model"] and cfg["model"] not in text_models \
            and not _looks_like_non_text_model(cfg["model"]):
        text_models.insert(0, cfg["model"])

    # 阶段2 文本润色也允许使用视觉模型（多模态模型通常也能 chat），所以合并进 text_models
    merged_text = list(dict.fromkeys(text_models + vision_models))

    all_models = list(dict.fromkeys(vision_models + text_models))
    note = vision_res.get("note") or text_res.get("note")
    source = "remote" if (vision_res.get("source") == "remote" or text_res.get("source") == "remote") else "fallback"
    # 阶段1 视觉默认：显式视觉模型 > 视觉列表首项（真能看图的模型）；不回退文本模型（看不了图）
    vision_default = cfg["vision_model"] or (vision_models[0] if vision_models else None) or None
    # 阶段2 文本默认：创作文本模型（如 deepseek）> 文本列表首项
    text_default = cfg.get("create_model") or (text_models[0] if text_models else None) or None
    return {
        "vision_models": vision_models,
        "text_models": merged_text,
        "all_models": all_models,
        "source": source,
        "note": note,
        "vision_default": vision_default,
        "text_default": text_default,
    }


def _bytes_to_data_url(image_bytes):
    """返回 (data_url, mime)。检测图片格式；非图片/空则抛 REVERSE_BAD_IMAGE。"""
    if not image_bytes:
        raise ApiError("REVERSE_BAD_IMAGE", "空图片")
    mime = "image/png"
    for sig, m in _MIME.items():
        if image_bytes[:len(sig)] == sig:
            mime = m
            break
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return "data:%s;base64,%s" % (mime, b64), mime


def _ext_json(content):
    """从模型输出中稳健提取 JSON 对象（去 ```json 包裹 / 截取首个 {...}）。"""
    if not content:
        return None
    s = content.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    if m:
        s = m.group(1)
    else:
        i = s.find("{")
        j = s.rfind("}")
        if i != -1 and j != -1 and j > i:
            s = s[i:j + 1]
    try:
        return json.loads(s)
    except Exception:
        return None


_STAGE1_SYSTEM = (
    "你是一个专业的 AI 绘画提示词反推引擎。用户会给你一张参考图。"
    "请仔细观察图片，提取可用于 Stable Diffusion / Flux 出图的提示词。"
    "按以下 JSON 格式【只输出】一个 JSON 对象（不要任何额外文字或解释）：\n"
    "{\n"
    '  "prompt": "英文逗号分隔的正向提示词，描述画面主体、构图、风格、画质词",\n'
    '  "negative_prompt": "英文逗号分隔的负向提示词",\n'
    '  "subject": "对画面主体的自然语言描述",\n'
    '  "composition": "构图描述",\n'
    '  "style": "风格判定",\n'
    '  "tags": ["关键词1", "关键词2"]\n'
    "}\n"
    "要求：只描述图中真实存在的元素，不要凭空臆造；风格与构图判断要具体。"
)

_STAGE2_SYSTEM = (
    "你是一个 AI 绘画提示词润色专家。下面是某视觉模型从一张参考图反推出的第一版提示词（JSON）。"
    "请对其进行润色，使其更通顺、更符合 Stable Diffusion / Flux 出图习惯、修饰词更专业，"
    "但【不改变】图中真实存在的主体/物体，不凭空添加不存在的元素。"
    "输出【只】一个 JSON 对象：\n"
    "{\n"
    '  "final_prompt": "润色后的英文正向提示词",\n'
    '  "final_negative": "润色后的英文负向提示词",\n'
    '  "subject": "润色后的主体描述（保持原语言）",\n'
    '  "composition": "润色后的构图描述",\n'
    '  "style": "润色后的风格判定",\n'
    '  "tags": ["关键词"]\n'
    "}\n"
    "要求：只输出 JSON，不要任何额外文字。"
)


def _stage1_vision(data_url, params, cfg):
    """阶段1：视觉模型反推初稿。失败显式 raise（CLOSE-02）。"""
    vision_model = cfg["vision_model"] or cfg["model"]
    user_text = "请反推这张图的提示词。语言：%s；粒度：%s；风格偏好：%s。" % (
        params.get("language", "zh"),
        params.get("detail", "standard"),
        params.get("style_preset", "general"),
    )
    messages = [
        {"role": "system", "content": _STAGE1_SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": user_text},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]
    msg = chat(messages, response_format={"type": "json_object"},
               model=vision_model, base_url=cfg["base_url"], api_key=cfg["api_key"],
               temperature=0.4, max_tokens=2000, timeout=240)
    if not msg:
        raise ApiError("REVERSE_VISION_FAIL",
                       "视觉反推（阶段1）未响应：%s" % (last_error() or "未知错误"))
    obj = _ext_json((msg or {}).get("content"))
    if not obj:
        raise ApiError("REVERSE_VISION_FAIL",
                       "视觉反推（阶段1）返回非 JSON：%s" % ((msg or {}).get("content") or "")[:300])
    return {
        "prompt": str(obj.get("prompt") or "").strip(),
        "negative_prompt": str(obj.get("negative_prompt") or "").strip(),
        "subject": str(obj.get("subject") or "").strip(),
        "composition": str(obj.get("composition") or "").strip(),
        "style": str(obj.get("style") or "").strip(),
        "tags": obj.get("tags") or [],
    }


def _stage2_polish(draft, params, cfg):
    """阶段2：文本模型润色。失败不阻塞，回退阶段1 并标记 polish_failed。"""
    user_text = json.dumps(draft, ensure_ascii=False)
    messages = [
        {"role": "system", "content": _STAGE2_SYSTEM},
        {"role": "user", "content": user_text},
    ]
    msg = chat(messages, response_format={"type": "json_object"},
               model=cfg["model"], base_url=cfg["base_url"], api_key=cfg["api_key"],
               temperature=0.6, max_tokens=1500, timeout=240)
    if not msg:
        logger.error("[reverse] stage2 polish failed: %s", last_error())
        return _fallback_final(draft, True)
    obj = _ext_json((msg or {}).get("content"))
    if not obj:
        logger.error("[reverse] stage2 returned non-json, fallback to draft")
        return _fallback_final(draft, True)
    return {
        "final_prompt": str(obj.get("final_prompt") or draft.get("prompt") or "").strip(),
        "final_negative": str(obj.get("final_negative") or draft.get("negative_prompt") or "").strip(),
        "subject": str(obj.get("subject") or draft.get("subject") or "").strip(),
        "composition": str(obj.get("composition") or draft.get("composition") or "").strip(),
        "style": str(obj.get("style") or draft.get("style") or "").strip(),
        "tags": obj.get("tags") or draft.get("tags") or [],
        "polish_failed": False,
    }


def _fallback_final(draft, failed):
    return {
        "final_prompt": draft.get("prompt", ""),
        "final_negative": draft.get("negative_prompt", ""),
        "subject": draft.get("subject", ""),
        "composition": draft.get("composition", ""),
        "style": draft.get("style", ""),
        "tags": draft.get("tags", []),
        "polish_failed": failed,
    }


def _save_reverse_record(image_bytes, mime, draft, final, cfg, params):
    """持久化源图 + 落库 reverse_prompts，返回 (rid, src_path)。"""
    rid = uid()
    os.makedirs(REVERSE_DIR, exist_ok=True)
    ext = _EXT.get(mime, "png")
    src_path = os.path.join(REVERSE_DIR, "%s.%s" % (rid, ext))
    try:
        with open(src_path, "wb") as f:
            f.write(image_bytes)
    except Exception:
        logger.exception("[reverse] save source image failed")
        src_path = ""
    tags = final.get("tags") or []
    if not isinstance(tags, list):
        tags = [str(tags)]
    try:
        conn = get_conn()
        try:
            insert_row(conn, "reverse_prompts", {
                "rid": rid,
                "source_image": src_path,
                "draft_prompt": draft.get("prompt", ""),
                "draft_negative": draft.get("negative_prompt", ""),
                "final_prompt": final.get("final_prompt", ""),
                "final_negative": final.get("final_negative", ""),
                "subject": final.get("subject", ""),
                "composition": final.get("composition", ""),
                "style": final.get("style", ""),
                "tags": json.dumps(tags, ensure_ascii=False),
                "stage1_model": cfg["vision_model"] or cfg["model"],
                "stage2_model": cfg["model"],
                "language": params.get("language", "zh"),
                "style_preset": params.get("style_preset", "general"),
                "detail": params.get("detail", "standard"),
            })
            conn.commit()
        finally:
            conn.close()
    except Exception:
        logger.exception("[reverse] insert record failed")
    return rid, src_path


def reverse_two_stage(image_bytes, params=None):
    """在线两阶段反推主入口。返回统一结果字典（含 rid）。"""
    params = params or {}
    cfg = _load_online_cfg()
    if not cfg["api_key"] or not cfg["model"]:
        raise ApiError("REVERSE_NO_ONLINE",
                       "未配置在线模型，请先在设置页配置创作模型（modelSettings.create.online）")
    data_url, mime = _bytes_to_data_url(image_bytes)
    draft = _stage1_vision(data_url, params, cfg)
    final = _stage2_polish(draft, params, cfg)
    rid, src_path = _save_reverse_record(image_bytes, mime, draft, final, cfg, params)
    return {
        "draft_prompt": draft.get("prompt", ""),
        "draft_negative": draft.get("negative_prompt", ""),
        "final_prompt": final.get("final_prompt", ""),
        "final_negative": final.get("final_negative", ""),
        "subject": final.get("subject", ""),
        "composition": final.get("composition", ""),
        "style": final.get("style", ""),
        "tags": final.get("tags", []),
        "stage1_model": cfg["vision_model"] or cfg["model"],
        "stage2_model": cfg["model"],
        "polish_failed": final.get("polish_failed", False),
        "rid": rid,
        "source_image": src_path,
    }


def reverse_two_stage_stream(image_bytes, params=None):
    """在线两阶段反推·流式生成器（SSE 事件源）。

    逐事件 yield dict，事件类型：
      stage_start  {type, stage(1|2), kind('vision'|'polish'), model, status:'running'}
      delta        {type, stage, content}                      ← 文本增量（实时）
      reasoning    {type, stage, content}                      ← 推理增量（DeepSeek-R1 等）
      stage_done   {type, stage, model, duration_ms, usage, draft?|final?}
      error        {type, stage, message}
      result       {type, draft, final, stage1_model, stage2_model, polish_failed}
      done         {type, rid}

    【模型解析·不准降级 / 不准本地 / 不准用图像模型】
      vision_model = params.vision_model（用户选）> 设置页 visionModel
      text_model   = params.text_model（用户选）> create.online.model（创作文本模型）
      任一为空即 error（不回退本地 Ollama、不静默用劣质/图像生成模型）。

    【日志】底层 chat_stream 已统一记录 request/response/error/duration_ms。
    【CLOSE-02】每阶段失败显式 yield error 后 return，不吞异常。
    """
    import time as _time
    params = params or {}
    cfg = _load_online_cfg()

    # 阶段1 只认视觉模型（用户选 > 设置页 visionModel）；绝不回退文本/图像模型
    vision_model = (params.get("vision_model") or "").strip() or cfg["vision_model"]
    # 阶段2 文本模型（用户选 > 创作文本模型 create.online.model）
    text_model = (params.get("text_model") or "").strip() or cfg["model"]

    if not cfg["api_key"]:
        yield {"type": "error", "stage": 0,
               "message": "未配置在线模型 Key：请在「设置 → 在线模型」填写创作模型账号的 API Key 后重试。"}
        return
    if not vision_model:
        yield {"type": "error", "stage": 0,
               "message": "未配置阶段1 视觉模型：请在「设置 → 在线图像生成」填写「视觉理解模型」，"
                          "或在本页「阶段1·视觉」下拉选择多模态模型。"}
        return
    if not text_model:
        yield {"type": "error", "stage": 0,
               "message": "未配置阶段2 文本模型：请在「设置 → 在线模型」配置创作文本模型，"
                          "或在本页「阶段2·文本」下拉选择文本模型。"}
        return

    try:
        data_url, mime = _bytes_to_data_url(image_bytes)
    except ApiError as e:
        yield {"type": "error", "stage": 0, "message": str(e.detail or e)}
        return

    # ---------- 阶段1：视觉反推初稿 ----------
    user_text = "请反推这张图的提示词。语言：%s；粒度：%s；风格偏好：%s。" % (
        params.get("language", "zh"),
        params.get("detail", "standard"),
        params.get("style_preset", "general"),
    )
    msgs1 = [
        {"role": "system", "content": _STAGE1_SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": user_text},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]

    yield {"type": "stage_start", "stage": 1, "kind": "vision",
           "model": vision_model, "status": "running"}
    draft = {}
    t0 = _time.time()
    try:
        for ev in chat_stream(msgs1, response_format={"type": "json_object"},
                              model=vision_model, temperature=0.4,
                              max_tokens=2000, timeout=240):
            if ev["type"] == "delta":
                yield {"type": "delta", "stage": 1, "content": ev["content"]}
            elif ev["type"] == "reasoning":
                yield {"type": "reasoning", "stage": 1, "content": ev["content"]}
            elif ev["type"] == "error":
                yield {"type": "error", "stage": 1,
                       "message": ev.get("error") or "视觉反推（阶段1）未响应"}
                return
            elif ev["type"] == "done":
                full = (ev.get("message") or {}).get("content") or ""
                obj = _ext_json(full)
                if not obj:
                    yield {"type": "error", "stage": 1,
                           "message": "视觉反推（阶段1）返回非 JSON：" + full[:300]}
                    return
                draft = {
                    "prompt": str(obj.get("prompt") or "").strip(),
                    "negative_prompt": str(obj.get("negative_prompt") or "").strip(),
                    "subject": str(obj.get("subject") or "").strip(),
                    "composition": str(obj.get("composition") or "").strip(),
                    "style": str(obj.get("style") or "").strip(),
                    "tags": obj.get("tags") or [],
                }
                yield {"type": "stage_done", "stage": 1, "model": vision_model,
                       "duration_ms": int((_time.time() - t0) * 1000),
                       "usage": ev.get("message", {}).get("usage", {}) or {},
                       "draft": draft}
    except Exception as e:
        logger.exception("[reverse] stage1 stream failed")
        yield {"type": "error", "stage": 1, "message": "视觉反推（阶段1）异常：" + str(e)[:300]}
        return

    # ---------- 阶段2：文本润色 ----------
    msgs2 = [
        {"role": "system", "content": _STAGE2_SYSTEM},
        {"role": "user", "content": json.dumps(draft, ensure_ascii=False)},
    ]

    yield {"type": "stage_start", "stage": 2, "kind": "polish",
           "model": text_model, "status": "running"}
    final = {}
    t0 = _time.time()
    try:
        for ev in chat_stream(msgs2, response_format={"type": "json_object"},
                              model=text_model, temperature=0.6,
                              max_tokens=1500, timeout=240):
            if ev["type"] == "delta":
                yield {"type": "delta", "stage": 2, "content": ev["content"]}
            elif ev["type"] == "reasoning":
                yield {"type": "reasoning", "stage": 2, "content": ev["content"]}
            elif ev["type"] == "error":
                # 阶段2 失败不阻塞：回退阶段1 结果（与 reverse_two_stage 行为一致）
                logger.error("[reverse] stage2 polish failed: %s", ev.get("error"))
                final = _fallback_final(draft, True)
                yield {"type": "stage_done", "stage": 2, "model": text_model,
                       "duration_ms": int((_time.time() - t0) * 1000),
                       "usage": {}, "final": final, "polish_failed": True}
                break
            elif ev["type"] == "done":
                obj = _ext_json((ev.get("message") or {}).get("content") or "")
                if not obj:
                    final = _fallback_final(draft, True)
                else:
                    final = {
                        "final_prompt": str(obj.get("final_prompt") or draft.get("prompt") or "").strip(),
                        "final_negative": str(obj.get("final_negative") or draft.get("negative_prompt") or "").strip(),
                        "subject": str(obj.get("subject") or draft.get("subject") or "").strip(),
                        "composition": str(obj.get("composition") or draft.get("composition") or "").strip(),
                        "style": str(obj.get("style") or draft.get("style") or "").strip(),
                        "tags": obj.get("tags") or draft.get("tags") or [],
                        "polish_failed": False,
                    }
                yield {"type": "stage_done", "stage": 2, "model": text_model,
                       "duration_ms": int((_time.time() - t0) * 1000),
                       "usage": ev.get("message", {}).get("usage", {}) or {},
                       "final": final}
    except Exception as e:
        logger.exception("[reverse] stage2 stream failed, fallback to draft")
        final = _fallback_final(draft, True)

    # ---------- 落库 + 收尾 ----------
    rid, src_path = _save_reverse_record(
        image_bytes, mime, draft, final,
        {"vision_model": vision_model, "model": text_model}, params)
    yield {"type": "result",
           "draft": draft, "final": final,
           "stage1_model": vision_model, "stage2_model": text_model,
           "polish_failed": final.get("polish_failed", False)}
    yield {"type": "done", "rid": rid}


def list_reverse_history(limit=50, offset=0):
    try:
        conn = get_conn()
        try:
            rows = fetch_all(
                conn,
                "SELECT rid, source_image, final_prompt, subject, style, "
                "stage1_model, stage2_model, created_at "
                "FROM reverse_prompts ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        logger.exception("[reverse] list history failed")
        return []


def get_reverse_record(rid):
    try:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT * FROM reverse_prompts WHERE rid=?", (rid,))
            return dict(row) if row else None
        finally:
            conn.close()
    except Exception:
        logger.exception("[reverse] get record failed")
        return None


def delete_reverse_record(rid):
    try:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT source_image FROM reverse_prompts WHERE rid=?", (rid,))
            if row and row.get("source_image") and os.path.exists(row["source_image"]):
                try:
                    os.remove(row["source_image"])
                except Exception:
                    pass
            conn.execute("DELETE FROM reverse_prompts WHERE rid=?", (rid,))
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception:
        logger.exception("[reverse] delete record failed")
        return False
