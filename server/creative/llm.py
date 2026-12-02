# -*- coding: utf-8 -*-
"""创意工坊·在线 LLM 统一封装（单一来源 + 全量调用日志）。

【为什么建这个文件】
项目里原本存在**两份完全重复的在线 LLM 配置读取**：
    server/routers.py:6585  _creative_online_llm()
    server/_creative_extras.py:45 _extras_online_llm()
同一份配置两处维护，改 key 要改两个地方（违反"禁止重复造轮子"）。
本模块收敛为**唯一实现**，上述两处改为委托本模块（行为不变）。

配置来源（单一）：设置页 `modelSettings.create.online` → (apiKey, model, baseUrl)
见 AGENTS.md「在线 LLM 配置单一来源红线」。

【日志铁律（用户最高权重要求）】
任何调用模型的操作必须打印完整 request（含完整 prompt）、response（含结果摘要）、
error（含平台返回的原始错误体）与 duration_ms，结构化单行 JSON 便于 grep。
本文件在**底层 HTTP 封装**统一实现，新增 provider 自动继承，不会漏记。
"""
import json
import time
import logging
import threading

import requests

logger = logging.getLogger("creative.llm")

#: 最近一次调用失败的原因（线程隔离，供上层把真实错误透出给用户）
_LAST_ERR = threading.local()


def last_error():
    """返回本线程最近一次模型调用失败的原因（"" 表示无）。

    用途：Agent 拿到 chat()==None 时，只能知道"没响应"，无法告诉用户为什么。
    有了这个，429 限流 / 401 key 错 / 404 模型不存在 都能原样透到前端弹窗，
    避免"点了没反应"（CLOSE-02 禁止静默吞异常）。
    """
    return getattr(_LAST_ERR, "msg", "")


def _set_last_error(msg):
    _LAST_ERR.msg = (msg or "")[:800]


def _localize_ark_error(status, body, model=""):
    """把方舟(Ark)/兼容 OpenAI 的 HTTP 错误体中文化为可行动提示。

    不改日志：调用方仍会 `_dump` 记录平台返回的原始 error_body（便于排障）。
    这里只负责把"用户看不懂的英文 400/404/429"翻译成"该去哪操作"。
    返回中文错误串（含一点平台 code 便于反馈给客服/社区）。
    """
    raw = (body or "")[:2000]
    code = ""
    plat_msg = ""
    # Ark 标准结构：{"error":{"code":..,"message":..}}（也可能整段就是文本）
    try:
        obj = json.loads(raw[:4000])
        err = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(err, dict):
            code = str(err.get("code") or "")
            plat_msg = str(err.get("message") or "")
        elif isinstance(err, str):
            plat_msg = err
    except Exception:
        pass
    low = (plat_msg + " " + code).lower()
    mtag = ("（模型「%s」）" % model) if model else ""

    if status == 401 or "Authentication" in code or "authentication" in low:
        return ("调用失败：API Key 无效或未授权（HTTP 401）%s。"
                "请到「设置 → 在线模型」检查 API Key 是否填写正确、是否已过期。" % mtag)
    if "NotFound" in code or "does not exist or you do not have access" in plat_msg \
            or status == 404:
        return ("调用失败：模型%s在当前账号未开通或无访问权限（平台 %s）。"
                "请到方舟控制台为该模型「开通服务」，或在模型选择器改选已开通的模型。"
                % (mtag, code or "404"))
    if "ModelNotOpen" in code or "has not activated" in plat_msg \
            or "not activated" in low:
        return ("调用失败：模型%s在当前账号尚未开通（平台 %s）。"
                "请到方舟控制台「开通模型服务」后重试。" % (mtag, code or ""))
    if status == 429 or "SetLimitExceeded" in code or "limit" in low \
            or "quota" in low or "RateLimit" in code:
        return ("调用失败：账号额度/调用次数已超限（平台 %s）%s。"
                "请到方舟控制台充值或等待额度周期恢复，或换用其他已开通模型。"
                % (code or "429", mtag))
    if status in (400, 422) or "InvalidParameter" in code or "Invalid" in code:
        return ("调用失败：请求被平台拒绝（HTTP %s，%s）%s。"
                "请检查模型是否支持该调用方式（例如图像/视频生成模型不能用于对话）。"
                % (status, code or "", mtag))
    # 兜底：仍保留原始平台信息（截断），绝不冒出"未知错误"
    return ("调用失败（HTTP %s%s）：%s。"
            % (status, mtag, (plat_msg or raw or "平台无返回")[:200]))


DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_TIMEOUT = 240


# ----------------------------------------------------------------------
# 配置（唯一来源）
# ----------------------------------------------------------------------
def _online_section():
    """读 settings.modelSettings.create.online 原始 dict（失败返回 {}）。"""
    try:
        from db import get_conn, get_setting
        conn = get_conn()
        try:
            ms = get_setting(conn, "modelSettings") or {}
        finally:
            conn.close()
        return ((ms.get("create") or {}).get("online") or {}) or {}
    except Exception:
        logger.exception("[llm] read online config failed")
        return {}


def online_llm():
    """读取在线 LLM 配置。返回 (apiKey, model, baseUrl)（缺项为空串）。

    唯一来源：settings 表 key='modelSettings' → create.online.{apiKey,model,baseUrl}。
    """
    onl = _online_section()
    return ((onl.get("apiKey") or "").strip(),
            (onl.get("model") or "").strip(),
            (onl.get("baseUrl") or "").strip())


def vision_llm():
    """读取「看图（多模态）」调用配置。返回 (apiKey, model, baseUrl)。

    优先级：env ARK_VISION_* > 设置页 create.online.visionModel（视觉模型，可选）
            > create.online.{apiKey,model,baseUrl}（回退文本模型配置）。

    【为什么要单独一个模型位 · 2026-09-16 实测】
    纯文本模型对带图请求**根本不会返回**：glm-5-2-260617 纯文本 3.6s 正常，
    带图 300s read timeout（连试两次一致）。看图类端点（看图灵感 / 从图到故事 /
    工作台看图模式）必须配一个真正支持视觉输入的模型（doubao-seed-1.6-vision、
    qwen-vl 等），否则功能永远"点了没反应"。故视觉模型独立可配、缺省回退文本配置
    （若同一 key/模型本身支持视觉，则无需额外配置）。
    """
    import os
    key, model, base = online_llm()
    onl = _online_section()
    vkey = (os.environ.get("ARK_VISION_API_KEY") or "").strip() \
        or (onl.get("visionApiKey") or "").strip() or key
    vmodel = (os.environ.get("ARK_VISION_MODEL") or "").strip() \
        or (onl.get("visionModel") or "").strip() or model
    vbase = (os.environ.get("ARK_VISION_BASE_URL") or "").strip() \
        or (onl.get("visionBaseUrl") or "").strip() or base
    return vkey, vmodel, vbase


def vision_model():
    """当前看图用的模型名（供响应里标注 / 前端提示）。"""
    return vision_llm()[1]


def ark_key():
    import os
    k = (os.environ.get("ARK_API_KEY") or "").strip()
    if k:
        return k
    k, _, _ = online_llm()
    return k


def ark_model():
    import os
    m = (os.environ.get("ARK_INSPIRE_MODEL") or "").strip()
    if m:
        return m
    _, m, _ = online_llm()
    return m or "deepseek-r1-250120"


def ark_url():
    _, _, base = online_llm()
    return ((base or DEFAULT_BASE_URL).rstrip("/") + "/chat/completions")


# ----------------------------------------------------------------------
# 底层 HTTP（统一日志：request / response / error / duration_ms）
# ----------------------------------------------------------------------
def _dump(event, **kw):
    """结构化单行 JSON 日志（便于 grep 'online_llm_'）。"""
    rec = {"event": event, "module": "creative.llm", "ts": int(time.time())}
    rec.update(kw)
    try:
        logger.info(json.dumps(rec, ensure_ascii=False))
    except Exception:
        # 日志本身失败不得影响主流程（CLOSE-02：但已尽力记录）
        logger.warning("[llm] dump failed event=%s", event)


def http_post_json(url, payload, headers=None, timeout=DEFAULT_TIMEOUT,
                   tag="llm"):
    """POST JSON 并返回 (ok, response_json_or_None, error_text)。

    【必须】全过程打点：request（完整 payload 含 prompt）、response（结果摘要）、
    error（平台原始错误体）、duration_ms。禁止只记 request 不记 response。
    """
    t0 = time.time()
    _dump("online_llm_request", tag=tag, url=url,
          model=(payload or {}).get("model", ""),
          request=payload)          # 完整 prompt 在此
    try:
        r = requests.post(
            url,
            headers={"Content-Type": "application/json", **(headers or {})},
            json=payload,
            timeout=timeout,
        )
    except Exception as e:
        _dump("online_llm_error", tag=tag, url=url,
              duration_ms=int((time.time() - t0) * 1000),
              error=str(e)[:1000])
        return False, None, str(e)[:500]

    dur = int((time.time() - t0) * 1000)
    if r.status_code != 200:
        _dump("online_llm_error", tag=tag, url=url, duration_ms=dur,
              http_status=r.status_code,
              error_body=r.text[:2000])     # 平台原始错误体必记（排障用）
        model_hint = (payload or {}).get("model", "") if isinstance(payload, dict) else ""
        return False, None, _localize_ark_error(r.status_code, r.text, model_hint)

    try:
        # 【mojibake 修复 · 2026-09-10】直接用原始 bytes UTF-8 解码，不依赖
        # resp.encoding（Ark 响应无 charset 时 requests 默认 ISO-8859-1 → 乱码）。
        data = json.loads(r.content.decode("utf-8", errors="replace"))
    except Exception:
        _dump("online_llm_error", tag=tag, url=url, duration_ms=dur,
              error_body="non-json: " + r.text[:500])
        return False, None, "非 JSON 响应"

    # 结果摘要（不把整包回包无脑入库，但保留关键字段）
    try:
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        summary = {
            "finish_reason": choice.get("finish_reason"),
            "has_content": bool(msg.get("content")),
            "content_len": len(msg.get("content") or ""),
            "tool_calls": len(msg.get("tool_calls") or []),
            "usage": data.get("usage") or {},
        }
    except Exception:
        summary = {}
    _dump("online_llm_response", tag=tag, url=url, duration_ms=dur,
          model=(payload or {}).get("model", ""), result_summary=summary)
    return True, data, ""


# ----------------------------------------------------------------------
# 对话封装
# ----------------------------------------------------------------------
def chat(messages, tools=None, temperature=0.7, max_tokens=2400,
         response_format=None, timeout=DEFAULT_TIMEOUT, model=None,
         base_url=None, api_key=None, llm_ctx=None):
    """调用在线模型，返回 message dict（含 content / tool_calls），失败返回 None。

    与 tools 互斥的 response_format 由调用方决定（Function Calling 时不传）。
    model：会话级模型覆盖（工作台下拉选择）；空则用设置页 ark_model()。
    base_url / api_key：在线配置覆盖，用于非方舟服务商（如硅基流动/通义）。
        不传则用设置页 modelSettings.create.online（ark_url/ark_key）。
        【反推提示词两阶段】阶段1 用 visionModel + 自定义 base_url/api_key，
        阶段2 用创作文本模型，均经此覆盖参数接入，复用统一日志与解析。
    """
    key = (api_key or "").strip() or ark_key()
    if not key:
        _dump("online_llm_error", tag="chat", error="未配置在线模型 key")
        return None
    if (base_url or "").strip():
        url = (base_url.rstrip("/") + "/chat/completions")
    else:
        url = ark_url()
    payload = {
        "model": (model or "").strip() or ark_model(),
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format

    # LLM 调用全量日志（旁路）
    _llm_log_id = None
    if llm_ctx:
        try:
            from llm_logs import start_llm_log, update_llm_log
            _llm_log_id = start_llm_log(
                kind=llm_ctx.get("kind") or "other",
                op_label=llm_ctx.get("op_label") or "模型调用",
                project_id=llm_ctx.get("project_id"),
                parent_id=llm_ctx.get("parent_id"),
                provider=llm_ctx.get("provider") or "online",
                model=payload.get("model") or "", prompt=json.dumps(messages, ensure_ascii=False)[:20000],
                op_key=llm_ctx.get("op_key"))
        except Exception as _le:
            logger.warning("[llm_logs] start failed: %s", _le)
            _llm_log_id = None

    ok, data, err = http_post_json(
        url, payload,
        headers={"Authorization": "Bearer " + key},
        timeout=timeout, tag="chat")
    if not ok or not data:
        _set_last_error(err)
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="failed", error=err or "在线模型返回为空")
            except Exception:
                pass
        return None
    try:
        msg = dict(data["choices"][0]["message"])
    except Exception:
        _dump("online_llm_error", tag="chat", error_body="响应缺少 choices[0].message")
        _set_last_error("响应缺少 choices[0].message")
        return None
    _set_last_error("")
    # 【指标展示】把 usage / model 随 message 一并带回，落库后前端可展示
    # token 与命中率；这些附加字段不会被回传模型（见 agent._assistant_msg），
    # 也不影响 chat_json 的 .get("content") 取用。
    msg["usage"] = data.get("usage") or {}
    msg["model"] = payload.get("model", "")
    if _llm_log_id:
        try:
            update_llm_log(_llm_log_id, status="done",
                           output=json.dumps(msg.get("content") or "", ensure_ascii=False)[:60000])
        except Exception:
            pass
    return msg


def chat_json(system_prompt, user_prompt, temperature=0.9, max_tokens=2400,
              model=None, base_url=None, api_key=None, timeout=DEFAULT_TIMEOUT,
              llm_ctx=None):
    """JSON 模式对话（全站唯一实现）。失败返回 None，不抛。

    失败原因用 last_error() 取（上层据此抛明确 ApiError，禁止静默）。
    model/base_url/api_key/timeout：透传 chat()，供不同用途覆盖（灵感/润色/剧本）。
    """
    msg = chat(
        [{"role": "system", "content": system_prompt},
         {"role": "user", "content": user_prompt}],
        temperature=temperature, max_tokens=max_tokens, model=model,
        base_url=base_url, api_key=api_key, timeout=timeout,
        response_format={"type": "json_object"},
        llm_ctx=llm_ctx,
    )
    return (msg or {}).get("content")


# ----------------------------------------------------------------------
# 看图（多模态）对话
# ----------------------------------------------------------------------
def _vision_parts(image_url, user_text):
    """构造多模态 user content：文本 + 图片。

    【血泪教训 · 2026-09-16】**绝不能把 image_url / base64 拼进文本**！
    图片必须走 `{"type":"image_url"}` 结构化消息，否则：
      ① 模型看不到图（只看到一串字符），看图功能名存实亡；
      ② data:base64 动辄几万字符，塞进文本直接挤爆上下文 → 平台返回空响应
         （表现为 503「在线模型未响应，请检查 ARK_API_KEY」，误导排查方向）。
    兼容 http(s) URL 与 data:image/...;base64, 两种形态（方舟/OpenAI 都支持）。
    """
    parts = []
    if (user_text or "").strip():
        parts.append({"type": "text", "text": user_text})
    parts.append({"type": "image_url", "image_url": {"url": image_url}})
    return parts


#: 看图调用超时。比文本短（默认 120s）：不支持视觉的模型会一直挂到超时，
#: 拖满 240s 用户只会觉得"点了没反应"；快速失败 + 明确文案体验更好。
VISION_TIMEOUT = 120


def chat_vision_json(system_prompt, user_text, image_url, temperature=0.8,
                     max_tokens=2400, model=None, timeout=VISION_TIMEOUT,
                     llm_ctx=None):
    """看图 + 强制 JSON 输出（全站唯一实现）。失败返回 None，原因见 last_error()。

    默认走 `vision_llm()`（视觉模型配置，缺省回退文本配置）。
    """
    vkey, vmodel, vbase = vision_llm()
    msg = chat(
        [{"role": "system", "content": system_prompt},
         {"role": "user", "content": _vision_parts(image_url, user_text)}],
        temperature=temperature, max_tokens=max_tokens,
        model=(model or "").strip() or vmodel or None,
        api_key=vkey, base_url=vbase, timeout=timeout,
        response_format={"type": "json_object"},
        llm_ctx=llm_ctx,
    )
    return (msg or {}).get("content")


def chat_vision(system_prompt, user_text, image_url, temperature=0.8,
                max_tokens=2400, model=None, timeout=VISION_TIMEOUT,
                llm_ctx=None):
    """看图对话（纯文本回复）。失败返回 None，原因见 last_error()。"""
    vkey, vmodel, vbase = vision_llm()
    msg = chat(
        [{"role": "system", "content": system_prompt},
         {"role": "user", "content": _vision_parts(image_url, user_text)}],
        temperature=temperature, max_tokens=max_tokens,
        model=(model or "").strip() or vmodel or None,
        api_key=vkey, base_url=vbase, timeout=timeout,
    )
    return (msg or {}).get("content")


# ----------------------------------------------------------------------
# 流式 chat（OpenAI 兼容 SSE 协议，含 function-calling 流式累积）
# ----------------------------------------------------------------------
def _iter_sse(resp):
    """逐行产出 SSE data 载荷（已剥掉 'data:' 前缀与 [DONE] 哨兵）。

    OpenAI/Ark 标准：`data: {json}\\n\\n`；结束行 `data: [DONE]`。

    【mojibake 修复 · 2026-09-10 创意工坊中文乱码根因】
    原先 `resp.iter_lines(decode_unicode=True)` 按 resp.encoding 解码；Ark 的
    SSE 响应（text/event-stream）常不带 charset，requests 默认把 resp.encoding
    当 ISO-8859-1，于是中文 UTF-8 字节被误解码成 mojibake（"è¢«å¬..."），
    入库后前端全乱。改为取原始 bytes + 手动 UTF-8 解码，彻底规避编码误判。
    """
    for raw in resp.iter_lines():   # 原始 bytes，不依赖 resp.encoding
        if not raw:
            continue
        if isinstance(raw, (bytes, bytearray)):
            line = raw.decode("utf-8", errors="replace")
        else:
            line = raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            return
        try:
            yield json.loads(payload)
        except Exception:
            continue


def chat_stream(messages, tools=None, temperature=0.7, max_tokens=2400,
                response_format=None, timeout=DEFAULT_TIMEOUT, model=None,
                llm_ctx=None):
    """在线 LLM 的流式封装：generator，逐事件产出。

    事件结构（dict）：
        {"type":"delta",      "content": "..."}                 ← 文本增量
        {"type":"tool",       "index": int,                     ← function-calling 增量（按 index 累积）
                             "id": "...", "name": "...",
                             "arguments_delta": "..."}
        {"type":"reasoning",  "content": "..."}                 ← 思考/推理增量（DeepSeek-R1 等）
        {"type":"usage",      "usage": {prompt_tokens, completion_tokens, ...}}
        {"type":"done",       "message": {content, tool_calls, usage, model}}
        {"type":"error",      "error": "..."}                   ← 协议/网络错误

    与 chat() 的关键差异：① 边生成边 yield 文本，调用方可实时刷新 UI；
    ② tool_calls 增量按 index 累积，调用方拿到的是"本次完整 tool_calls 列表"；
    ③ 支持 stream_options.include_usage，结束时回传 usage 便于记录 token。

    全程打点（用户最高权重·日志铁律）：request（含完整 prompt）、response
    摘要（最终 usage + content 长度 + tool_calls 数）、error（原始错误体）、
    duration_ms。
    """
    key = ark_key()
    if not key:
        _dump("online_llm_error", tag="chat_stream", error="未配置在线模型 key")
        yield {"type": "error", "error": "未配置在线模型 Key"}
        return

    model_use = (model or "").strip() or ark_model()
    # 非文本模型拦截（图像/视频/音频/向量）：提前给中文可行动提示，
    # 避免用户面对平台返回的英文 400（"does not support this api"）无从下手。
    try:
        from ai_local import _looks_like_non_text_model
    except Exception:
        _looks_like_non_text_model = None
    if _looks_like_non_text_model and _looks_like_non_text_model(model_use):
        msg = ("模型「%s」不是文本/多模态对话模型（疑似图像/视频生成模型），无法用于对话或提示词反推。"
               "请在模型选择器改选文本对话模型（如 deepseek-* / doubao-seed-1-6 / qwen-* 的对话版）。"
               % model_use)
        _dump("online_llm_error", tag="chat_stream", model=model_use, error=msg)
        yield {"type": "error", "error": msg}
        return

    payload = {
        "model": model_use,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format

    _llm_log_id = None
    if llm_ctx:
        try:
            from llm_logs import start_llm_log, append_token, update_llm_log
            _llm_log_id = start_llm_log(
                kind=llm_ctx.get("kind") or "other",
                op_label=llm_ctx.get("op_label") or "模型调用",
                project_id=llm_ctx.get("project_id"),
                parent_id=llm_ctx.get("parent_id"),
                provider=llm_ctx.get("provider") or "online",
                model=payload.get("model") or "", prompt=json.dumps(messages, ensure_ascii=False)[:20000],
                op_key=llm_ctx.get("op_key"))
        except Exception as _le:
            logger.warning("[llm_logs] start failed: %s", _le)
            _llm_log_id = None

    t0 = time.time()
    _dump("online_llm_request", tag="chat_stream",
          url=ark_url(), model=payload["model"], request=payload)
    try:
        resp = requests.post(
            ark_url(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + key},
            json=payload, timeout=timeout, stream=True)
    except Exception as e:
        _dump("online_llm_error", tag="chat_stream",
              duration_ms=int((time.time() - t0) * 1000), error=str(e)[:1000])
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="failed", error="连接失败：" + str(e)[:300])
            except Exception:
                pass
        yield {"type": "error", "error": "连接失败：" + str(e)[:300]}
        return

    if resp.status_code != 200:
        body = resp.text[:2000]
        _dump("online_llm_error", tag="chat_stream",
              duration_ms=int((time.time() - t0) * 1000),
              http_status=resp.status_code, error_body=body)  # 平台原始错误体必记
        # 把不透明的平台错误中文化（404 未开通 / 429 超限 / 401 key 错 …），
        # 让前端弹窗直接给出可行动指引，杜绝"未知错误"。
        if _llm_log_id:
            try:
                update_llm_log(_llm_log_id, status="failed", error=body[:1000])
            except Exception:
                pass
        yield {"type": "error",
               "error": _localize_ark_error(resp.status_code, body, payload.get("model", ""))}
        return

    # 累积器
    content_parts = []
    reasoning_parts = []
    tool_calls_by_index = {}   # index -> {id, type, function:{name, arguments}}
    usage = {}
    finish_reason = None
    last_model = payload["model"]

    for chunk in _iter_sse(resp):
        # 顶层 usage（仅在最后若干 chunk 出现，带 stream_options.include_usage）
        if isinstance(chunk.get("usage"), dict) and chunk["usage"]:
            usage = chunk["usage"]
        choices = chunk.get("choices") or []
        if not choices:
            continue
        ch0 = choices[0]
        if ch0.get("finish_reason"):
            finish_reason = ch0["finish_reason"]
        delta = ch0.get("delta") or {}
        last_model = chunk.get("model") or last_model

        # 文本增量
        piece = delta.get("content")
        if piece:
            content_parts.append(piece)
            if _llm_log_id:
                try:
                    append_token(_llm_log_id, "content", piece)
                except Exception:
                    pass
            yield {"type": "delta", "content": piece}

        # 推理/思考增量（DeepSeek-R1 等会回 reasoning_content）
        rpiece = delta.get("reasoning_content")
        if rpiece:
            reasoning_parts.append(rpiece)
            if _llm_log_id:
                try:
                    append_token(_llm_log_id, "reasoning", rpiece)
                except Exception:
                    pass
            yield {"type": "reasoning", "content": rpiece}

        # 工具调用增量（按 index 累积，name/id 仅首块出现）
        for tc in (delta.get("tool_calls") or []):
            idx = tc.get("index", 0)
            cur = tool_calls_by_index.get(idx)
            if cur is None:
                cur = {"id": "", "type": "function",
                       "function": {"name": "", "arguments": ""}}
                tool_calls_by_index[idx] = cur
            if tc.get("id"):
                cur["id"] = tc["id"]
            fn = tc.get("function") or {}
            if fn.get("name"):
                cur["function"]["name"] = fn["name"]
            arg_delta = fn.get("arguments") or ""
            if arg_delta:
                cur["function"]["arguments"] += arg_delta
                yield {"type": "tool", "index": idx, "id": cur["id"],
                       "name": cur["function"]["name"],
                       "arguments_delta": arg_delta}

    dur = int((time.time() - t0) * 1000)
    full_content = "".join(content_parts)
    full_reasoning = "".join(reasoning_parts)
    full_tool_calls = [tool_calls_by_index[i] for i in sorted(tool_calls_by_index.keys())]

    final_msg = {
        "role": "assistant",
        "content": full_content,
        "tool_calls": full_tool_calls or None,
    }
    if usage:
        final_msg["usage"] = usage
    final_msg["model"] = last_model
    final_msg["reasoning"] = full_reasoning
    final_msg["finish_reason"] = finish_reason

    _dump("online_llm_response", tag="chat_stream", duration_ms=dur,
          model=last_model,
          result_summary={"content_len": len(full_content),
                          "reasoning_len": len(full_reasoning),
                          "tool_calls": len(full_tool_calls),
                          "usage": usage})
    yield {"type": "usage", "usage": usage}
    if _llm_log_id:
        try:
            update_llm_log(_llm_log_id, status="done", duration_ms=int((time.time() - t0) * 1000))
        except Exception:
            pass
    yield {"type": "done", "message": final_msg}


# ----------------------------------------------------------------------
# 可用模型列表 / 连通性测试（创作工作台「模型选择 + 测试对话」）
# ----------------------------------------------------------------------
def _models_url():
    """由 baseUrl 推导 /models 地址。

    【坑·复用 online_img_gen.get_online_img_models 的经验】用户可能把完整端点
    （.../chat/completions、.../images/generations）填进 API 地址，直接拼会得出
    .../chat/completions/models 这类不存在的 URL → 404。故先剥离已知后缀。
    """
    _, _, base = online_llm()
    base = ((base or DEFAULT_BASE_URL).rstrip("/"))
    for suffix in ("/chat/completions", "/images/generations",
                   "/contents/generations/tasks", "/contents/generations"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base + "/models"


def list_models(timeout=20):
    """拉取在线 LLM 可用模型列表。返回 {"models":[...], "source":..., "note":...}。

    走 OpenAI 兼容 GET {baseUrl}/models（火山方舟 Ark 同源）。失败时 note 带
    平台原始错误，便于前端提示「key 错 / 地址错」，不静默吞（CLOSE-02）。
    """
    key = ark_key()
    if not key:
        return {"models": [], "source": "none",
                "note": "未配置在线模型 Key，请到「设置 → 在线 LLM」填写"}
    url = _models_url()
    t0 = time.time()
    try:
        r = requests.get(url, headers={"Authorization": "Bearer " + key},
                         timeout=timeout)
    except Exception as e:
        _dump("online_llm_error", tag="list_models", url=url,
              duration_ms=int((time.time() - t0) * 1000), error=str(e)[:500])
        return {"models": [], "source": "none", "note": "连接失败：" + str(e)[:200]}
    dur = int((time.time() - t0) * 1000)
    if r.status_code != 200:
        _dump("online_llm_error", tag="list_models", url=url, duration_ms=dur,
              http_status=r.status_code, error_body=r.text[:1000])
        return {"models": [], "source": "none",
                "note": "拉取失败 HTTP %s：%s" % (r.status_code, r.text[:300])}
    try:
        data = r.json()
        ids = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
    except Exception:
        return {"models": [], "source": "none", "note": "响应不是合法 JSON"}
    _dump("online_llm_response", tag="list_models", url=url, duration_ms=dur,
          result_summary={"count": len(ids)})
    if not ids:
        return {"models": [], "source": "none", "note": "平台返回的模型列表为空"}
    # current = 设置里已配置的模型（用户自己选过的，通常才是真正可调用的）。
    # 平台 /models 会返回很多「可见但未开通」的模型（如 doubao-lite-* 对该 key 404），
    # 前端默认应选中 current 而不是列表第一项，否则一上手就测试失败。
    _, cur, _ = online_llm()
    return {"models": ids, "source": "remote", "note": None, "current": cur}


def _sse_content_iter(resp, on_chunk=None):
    """解析 SSE 流：逐块产出 delta.content，并累加 usage。

    OpenAI/Ark 格式：每行 `data: {json}`，结束行 `data: [DONE]`。
    usage 需请求带 `stream_options: {"include_usage": true}` 才有（不支持则记 0）。

    【mojibake 修复 · 2026-09-10】同 _iter_sse：取原始 bytes 手动 UTF-8 解码，
    不依赖 resp.encoding（Ark SSE 无 charset 时默认 ISO-8859-1 会乱码）。
    """
    content_parts, usage = [], {}
    for raw in resp.iter_lines():
        if not raw:
            continue
        if isinstance(raw, (bytes, bytearray)):
            line = raw.decode("utf-8", errors="replace")
        else:
            line = raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except Exception:
            continue
        if isinstance(chunk.get("usage"), dict) and chunk["usage"]:
            usage = chunk["usage"]
        try:
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
        except Exception:
            continue
        piece = delta.get("content") or ""
        if piece:
            content_parts.append(piece)
            if on_chunk:
                on_chunk(piece)
    return "".join(content_parts), usage


def test_chat(message, model=None, stream=False, timeout=120, on_chunk=None):
    """连通性测试对话：用设置里的 key/地址调一次 chat/completions。

    返回 dict：{ok, content, model, duration_ms, usage, stream, error}
    stream=True 时逐块回调 on_chunk（供测试窗口实时显示），最终仍返回完整 content。
    """
    key = ark_key()
    if not key:
        return {"ok": False, "error": "未配置在线模型 Key，请到「设置 → 在线 LLM」填写"}
    url = ark_url()
    model = (model or "").strip() or ark_model()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": message or "你好"}],
        "max_tokens": 200,
        "temperature": 0.7,
    }
    t0 = time.time()
    if stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        _dump("online_llm_request", tag="test_chat_stream", url=url,
              model=model, request=payload)
        try:
            r = requests.post(
                url, headers={"Content-Type": "application/json",
                              "Authorization": "Bearer " + key},
                json=payload, timeout=timeout, stream=True)
        except Exception as e:
            _dump("online_llm_error", tag="test_chat_stream", url=url,
                  duration_ms=int((time.time() - t0) * 1000), error=str(e)[:500])
            return {"ok": False, "error": "连接失败：" + str(e)[:300]}
        if r.status_code != 200:
            body = r.text[:500]
            _dump("online_llm_error", tag="test_chat_stream", url=url,
                  http_status=r.status_code, error_body=body)
            return {"ok": False, "error": "HTTP %s：%s" % (r.status_code, body)}
        content, usage = _sse_content_iter(r, on_chunk=on_chunk)
        dur = int((time.time() - t0) * 1000)
        _dump("online_llm_response", tag="test_chat_stream", url=url,
              duration_ms=dur, model=model,
              result_summary={"len": len(content), "usage": usage})
        return {"ok": True, "content": content, "model": model,
                "duration_ms": dur, "usage": usage, "stream": True}

    ok, data, err = http_post_json(
        url, payload, headers={"Authorization": "Bearer " + key},
        timeout=timeout, tag="test_chat")
    dur = int((time.time() - t0) * 1000)
    if not ok or not data:
        return {"ok": False, "error": err or "无响应"}
    try:
        content = data["choices"][0]["message"].get("content") or ""
    except Exception:
        return {"ok": False, "error": "响应缺少 choices[0].message"}
    return {"ok": True, "content": content, "model": model,
            "duration_ms": dur, "usage": data.get("usage") or {},
            "stream": False}
