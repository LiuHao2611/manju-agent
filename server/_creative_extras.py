# -*- coding: utf-8 -*-
"""
创意工坊·后续任务端点（任务 1/2/3/4/5/6/7 落地）：
  - 灵感触发第三实体 /creative/inspire_image（看图，温度0.8）
  - 从图到故事 /creative/img2story（人物小传 / 场景设定 / 剧情钩子 / 分镜灵感）
  - 剧情卡 → creative_hooks 一键存为剧本钩子（任务1·下游落地）
  - 词条审核待办队列（任务4，DB creative_lexicon_pending + creative_lexicon_personal + creative_word_favorites）
  - 我的词库 /creative/lex/personal* （任务7）
  - 词条动态增长统计 /creative/word_stat （任务5）
  - 导演 Agent 协同 /creative/director_* + /creative/adopt （任务6）

设计契约：
  - 入参全部 POST JSON（图片相关走 /creative/inspire_image 与 /creative/img2story multipart）
  - 出参一律走 common.ok() 信封；失败抛 ApiError 由全局 handler 兜底
  - 词条库写操作幂等：creative_word_stats.hashkey 做 INSERT … ON CONFLICT
"""
import os
import re
import time
import json
import uuid
import base64
import asyncio
import logging
import requests
import io
from fastapi import Request
from fastapi.responses import StreamingResponse

from db import (
    get_conn, fetch_one, fetch_all, insert_row, update_row,
    delete_row, list_rows, count_rows, uid, SINGLE_USER_ID,
)
from common import ok, ApiError

# 记忆与上下文工程（2026-09-10 新增）：核心记忆 / 笔记 / 压缩 / 召回
# 逻辑在 server/creative/memory.py，本文件只挂端点（遵守 routers.py 外观红线）
from creative import memory as CMEM

# M1 词库层（2026-09-09 新增）：落库检索 + 审核入正式库
# 逻辑在 server/creative/dictionary.py，本文件只挂端点（遵守 routers.py 外观红线）
from creative.dictionary import (
    search_dictionary, get_stats, upsert_tag, find_similar,
    ensure_tables, build_index, seed_from_lexicon, invalidate,
    STATUS_ACTIVE,
)

# 与 routers.py 复用：全局 ARK 模型 + 调用通道
ARK_CHAT_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
ARK_VISION_URL = ARK_CHAT_URL  # 同一端点，消息里塞 image_url
ARK_TIMEOUT = 240

logger = logging.getLogger("creative_extras")


# ----------------------------------------------------------------------
# ARK 在线 DeepSeek 调用（与 routers.py 内 _ark_chat_json 同样的签名）
# ----------------------------------------------------------------------
def _extras_online_llm():
    """在线 LLM 配置：设置页 modelSettings.create.online。

    2026-09-09 收敛：本函数与 routers.py:_creative_online_llm 曾是**两份重复实现**，
    现统一委托 `creative.llm.online_llm()`（唯一来源），本文件保留包装以兼容
    既有调用点，行为不变。
    """
    try:
        from creative.llm import online_llm
        return online_llm()
    except Exception:
        return "", "", ""


def _extras_ark_key():
    try:
        from creative.llm import ark_key
        return ark_key()
    except Exception:
        return (os.environ.get("ARK_API_KEY") or "").strip()


def _extras_ark_model():
    try:
        from creative.llm import ark_model
        return ark_model()
    except Exception:
        return (os.environ.get("ARK_INSPIRE_MODEL") or "").strip() or "deepseek-r1-250120"


def _extras_ark_url():
    try:
        from creative.llm import ark_url
        return ark_url()
    except Exception:
        return "https://ark.cn-beijing.volces.com/api/v3/chat/completions"


def record_gen_history(kind, title, input_obj, result_obj, model=""):
    """创意工坊生成历史落库（灵感/看图/图生故事/润色通用）。

    2026-09-05 新增：每次在线 LLM 成功生成，不论用户是否采纳（收藏/存钩子/
    存配方）都写一条 creative_gen_history，供「生成历史」页查看与载入复用。
    落库失败不阻断主流程（结果照样返回给用户），但打 ERROR 日志（不静默）。
    返回 gen_id；失败返回 None。
    """
    try:
        gen_id = uid()
        conn = get_conn()
        try:
            conn.execute(
                """INSERT INTO creative_gen_history
                   (gen_id, kind, title, input_json, result_json, model)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    gen_id,
                    str(kind)[:32],
                    str(title or "")[:200],
                    json.dumps(input_obj or {}, ensure_ascii=False)[:4000],
                    json.dumps(result_obj or {}, ensure_ascii=False),
                    str(model or "")[:120],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return gen_id
    except Exception:
        logger.exception("record_gen_history fail kind=%s", kind)
        return None


def _extras_chat_json(system_prompt, user_prompt, temperature=0.9, max_tokens=2400,
                      image_url=None, llm_ctx=None):
    """创意工坊在线 DeepSeek 调用（带 fallback）。失败返回 None，不抛。

    2026-09-09 收敛：委托 `creative.llm.chat_json`，复用统一的底层日志
    （request 含完整 prompt / response 摘要 / error 原始错误体 / duration_ms）。

    2026-09-16 补齐看图：传 `image_url` 时改走 `creative.llm.chat_vision_json`
    （结构化多模态消息传图）。**禁止把图片 URL / base64 拼进 user_prompt** ——
    那样模型看不到图、几万字符 base64 还会挤爆上下文（真实故障：看图端点一直
    返回 503，文案却误导成「请检查 ARK_API_KEY」）。
    """
    try:
        from creative import llm as _CLLM
        if (image_url or "").strip():
            return _CLLM.chat_vision_json(system_prompt, user_prompt, image_url,
                                          temperature=temperature,
                                          max_tokens=max_tokens,
                                          llm_ctx=llm_ctx)
        return _CLLM.chat_json(system_prompt, user_prompt,
                               temperature=temperature, max_tokens=max_tokens,
                               llm_ctx=llm_ctx)
    except Exception as e:
        logger.warning("extras chat err: %s", str(e)[:200])
        return None


def _extras_fail_hint(prefix="", image=False):
    """在线调用失败时的可排障文案：带上底层真实错误，不再一句「请检查 ARK_API_KEY」。

    image=True 时额外识别「带图超时」——这是**纯文本模型被当视觉模型用**的典型症状
    （实测 glm-5-2-260617：纯文本 3.6s 正常，带图必 read timeout），直接给出
    「去设置页配视觉模型」的可行动指引，避免用户对着超时反复重试。
    """
    err, vmodel = "", ""
    try:
        from creative import llm as _CLLM
        err = (_CLLM.last_error() or "").strip()
        if image:
            vmodel = _CLLM.vision_model()
    except Exception:  # noqa: BLE001
        pass
    head = prefix or "在线模型未响应"
    low = err.lower()
    if image and ("timed out" in low or "timeout" in low):
        return ("%s：图片请求超时（%s）。当前看图模型「%s」可能不支持图片输入，"
                "请到设置页「AI 模型 → 视觉模型（看图用）」配置支持视觉的模型"
                "（如 doubao-seed-1.6-vision / qwen-vl 系列）"
                % (head, err[:120], vmodel or "未配置"))
    if err:
        return "%s：%s（可在设置页确认在线模型与额度）" % (head, err[:200])
    return "%s（请确认设置页已配置在线模型且额度充足）" % head


def _extras_vision_model():
    """看图调用标注用的模型名（视觉模型优先，缺省回退文本模型）。"""
    try:
        from creative.llm import vision_model
        return vision_model() or _extras_ark_model()
    except Exception:  # noqa: BLE001
        return _extras_ark_model()


def _extras_extract_json(text):
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`").strip()
        if s.lower().startswith("json"):
            s = s[4:].strip()
    cands = [s]
    if "{" in s and "}" in s:
        cands.append(s[s.find("{"):s.rfind("}") + 1])
    for c in cands:
        try:
            return json.loads(c)
        except Exception:
            continue
    return None


def _extras_norm_rows(obj, key, fields):
    raw = ((obj or {}).get(key) or [])
    if not isinstance(raw, list):
        return []
    out = []
    for c in raw[:5]:  # 看图任务允许产出更多（5 条）
        if not isinstance(c, dict):
            continue
        row = {}
        for f, lim in fields.items():
            row[f] = str(c.get(f) or "")[:lim]
        if any(row.values()):
            out.append(row)
    return out


# ======================================================================
# 1. 灵感触发第三实体 /creative/inspire_image（看图触发，温度0.8）
#
# 设计意图：除"词条组合 / 主题"外，第三种灵感来源——上传一张参考图，
#   让模型看着图联想出三类灵感卡（画面 / 剧情 / 情绪）。
#   温度 0.8（介于润色 0.6 与纯灵感 0.9 之间，看图要给联想空间）。
#   走 ARK Vision（同一通道，user message 里塞 image_url）。
# ======================================================================
INSPIRE_IMAGE_SYSTEM_PROMPT = """# 角色
你是"灵感企划官·看图版"。给你一张参考图，你要根据画面内容推导出三类卡片供短视频创作者继续创作：
画面卡（visual）/ 剧情卡（story）/ 情绪卡（mood）。

# 输出格式（必须是合法 JSON，不要任何解释文本）
{
  "cards": {
    "visual": [
      {"title":"…", "zh_desc":"中文画面描述", "en_prompt":"英文AI绘画提示词", "downstream":"建议下游用法（参考图/底图/氛围片）"}
    ],
    "story": [
      {"title":"…", "character":"涉及的可能人物", "conflict":"潜在冲突", "hook":"…"}
    ],
    "mood": [
      {"title":"…", "atmosphere":"氛围基调", "style_guide":"风格指引"}
    ]
  },
  "suggested_assets": ["可能沉淀的角色 / 场景 / 道具"],
  "caution": ["与画面不符 / 越界的提示"]
}

约束：
1. 三类卡片各 3-5 条；
2. visual.en_prompt 必须是可直接喂模型的中英混合长描述（≥40 词），含构图、光线、镜头、风格；
3. 不要胡编图中没有的元素（场景/人物/服装），但允许"相似联想"（如古装 → 联想到古风短剧的人设思路）；
4. 全部中文表达（除 en_prompt 字段）。
"""


def _file_to_data_url(path):
    """读本地图片为 data URL（ARK 支持 base64 内嵌图）。"""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "webp": "image/webp", "gif": "image/gif"}.get(ext, "application/octet-stream")
    with open(path, "rb") as f:
        return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode("ascii"))


# ======================================================================
# 2. 从图到故事 /creative/img2story（人物小传 / 场景设定 / 剧情钩子 / 分镜灵感）
#
# 设计思路 §6.2：上传一张图，让模型"看图讲故事"。
#   4 个分区：character_brief / scene_setup / plot_hook / shot_inspiration
# ======================================================================
IMG2STORY_SYSTEM_PROMPT = """# 角色
你是"看图讲故事"的创意编剧。用户给你一张图，你输出四个分区：
- character_brief：图中人物的简介（小传风格，2-3 段，含年龄、气质、可能身份、性格）
- scene_setup：场景设定（时间/地点/光线/色调/构图要点）
- plot_hook：基于本图可拓展的剧情钩子（3-5 条，一句话钩子）
- shot_inspiration：分镜灵感（4-6 条，每条给镜头机位、景别、动作建议）

# 输出格式（必须是合法 JSON，不要任何解释文本）
{
  "character_brief": "…",
  "scene_setup": "…",
  "plot_hook": ["…", "…"],
  "shot_inspiration": [
    {"beat": "开场", "shot": "全景 / 远景", "camera": "略仰拍", "action": "人物出场动作描述"}
  ],
  "summary": "一句话总结这张图的故事方向"
}

约束：
1. 不胡编图里没有的元素，但允许联想（比如古装 → "古风短剧里这是…")；
2. shot_inspiration 严格 4-6 条，分镜节奏拉开（开场→对峙→转折→收尾）；
3. 中文输出，剧本可读性强。
"""


# ======================================================================
# 4. 词条 hash 工具（动态增长统计 + 反推入库复用）
# ======================================================================
def _word_hash(zh, en, group):
    """同 zh+en+group 视为同一条累计；strip 大小写空白。"""
    z = (zh or "").strip().lower()
    e = (en or "").strip().lower()
    g = (group or "").strip().lower()
    return "h_" + uuid.uuid5(uuid.NAMESPACE_URL, "%s\x1f%s\x1f%s" % (z, e, g)).hex


def _bump_word_stat(zh, en, group, add=0, adopt=0, success=0):
    """写入/累加词条使用统计。"""
    if not zh:
        return
    hk = _word_hash(zh, en, group)
    conn = get_conn()
    try:
        conn.execute(
            """INSERT INTO creative_word_stats (hashkey, zh, en, group_name, add_count, adopt_count, success_count)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(hashkey) DO UPDATE SET
                 add_count = add_count + excluded.add_count,
                 adopt_count = adopt_count + excluded.adopt_count,
                 success_count = success_count + excluded.success_count,
                 last_used_at = strftime('%s','now')""",
            (hk, zh, en, group, int(add), int(adopt), int(success)),
        )
        conn.commit()
    finally:
        conn.close()


# ======================================================================
# 注册全部端点（在 routers.py 末尾 import 时被调用）
# ======================================================================
# ----------------------------------------------------------------------
# M1-2 导演预审（规则层）：查重 + 明显垃圾词（2026-09-09 新增）
# 手册 §4 M1-2：「导演预审(明显垃圾/重复→verdict=建议驳回)」。
# 规则层同步执行（零延迟、零额度消耗）；LLM 深度审查在 M4-2 追加。
# ----------------------------------------------------------------------
_CJK_RE_PRECHECK = re.compile(r"[\u4e00-\u9fff]")
_SYMBOL_ONLY_RE = re.compile(r"^[\d\W_]+$")


def _director_precheck(conn, zh, en):
    """导演预审：返回 (verdict, note, similar_word)。

    verdict ∈ 建议通过 / 建议驳回 / 待定
    """
    # ① 查重：与已入库 active 词条相似度 ≥0.9 → 建议驳回（手册硬规则）
    try:
        sims = find_similar(conn, zh, en, threshold=0.9)
        if sims:
            return ("建议驳回",
                    "与已入库词条『%s』重复（相似度 %.2f），建议驳回"
                    % (sims[0][0]["zh"], sims[0][1]),
                    sims[0][0]["zh"])
    except Exception:
        logger.exception("[precheck] find_similar failed (non-fatal)")

    # ② 明显垃圾词规则
    if len(zh) > 30:
        return ("建议驳回", "词条过长（%d 字 > 30），疑似非标准词条" % len(zh), "")
    if not _CJK_RE_PRECHECK.search(zh):
        return ("建议驳回", "词条不含中文字符，无法作为标准中文词条入库", "")
    if _SYMBOL_ONLY_RE.match(zh):
        return ("建议驳回", "纯符号/数字，无实际语义", "")

    # ③ 缺 en：数据完整性铁律要求 zh/en/category/source 四字段齐全才能入正式库
    if not en:
        return ("待定", "缺少英文对应词，建议补充后再通过入正式词库", "")

    return ("建议通过", "", "")


def register(api):
    """把全部新端点挂到 FastAPI `api` 实例上，由 routers.py 尾部导入触发。
    这样既不破坏门面结构，也让创意工坊扩展集中在一个文件、便于回滚。"""

    # ----- 1. 灵感触发第三实体：看图 -----
    @api.post("/creative/inspire_image")
    async def creative_inspire_image(req: Request):
        """body: { image_url } 或 multipart image 文件。"""
        ctype = (req.headers.get("content-type") or "").lower()
        image_url = None
        if "multipart/form-data" in ctype:
            try:
                form = await req.form()
                f = form.get("image")
                if not f or not hasattr(f, "file"):
                    raise ApiError("NO_IMAGE", "请上传一张参考图")
                fn = "%s_rev.png" % uuid.uuid4().hex[:12]
                tmp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp", "rev")
                os.makedirs(tmp_dir, exist_ok=True)
                local_p = os.path.join(tmp_dir, fn)
                with open(local_p, "wb") as out:
                    out.write(f.file.read() if hasattr(f, "file") else f.read())
                image_url = _file_to_data_url(local_p)
            except ApiError:
                raise
            except Exception as e:
                raise ApiError("UPLOAD_FAIL", "参考图读取失败：%s" % str(e)[:200])
        else:
            b = await req.json()
            image_url = (b.get("image_url") or "").strip()
            if not image_url:
                raise ApiError("NO_IMAGE", "请上传一张参考图或提供 image_url")
            if not image_url.startswith("http") and not image_url.startswith("data:"):
                raise ApiError("BAD_IMAGE_URL", "仅支持 http(s) URL 或 multipart 上传")

        # 与原 inspire 共享同一 ARK 通道，温度 0.8（介于 0.6 润色 和 0.9 灵感 之间）
        # 图片经多模态消息传入（image_url=），不拼进文本
        raw = _extras_chat_json(
            INSPIRE_IMAGE_SYSTEM_PROMPT,
            "[看图触发] 请仔细观察参考图，严格按 System Prompt 输出三类灵感卡（visual/story/mood）。",
            temperature=0.8,
            max_tokens=2400,
            image_url=image_url,
            llm_ctx={"kind": "inspire_image", "op_label": "看图灵感"},
        )
        if not raw:
            raise ApiError("INSPIRE_IMAGE_FAIL",
                           _extras_fail_hint("看图灵感失败", image=True))
        obj = _extras_extract_json(raw)
        if not obj:
            raise ApiError("INSPIRE_BAD_JSON", "灵感触发（图）返回的不是合法 JSON：%s" % (raw or "")[:300])

        visual = _extras_norm_rows(obj, "visual",
            {"title": 60, "zh_desc": 1200, "en_prompt": 2000, "downstream": 300})
        story = _extras_norm_rows(obj, "story",
            {"title": 60, "character": 600, "conflict": 600, "hook": 600})
        mood = _extras_norm_rows(obj, "mood",
            {"title": 60, "atmosphere": 600, "style_guide": 600})
        if not (visual or story or mood):
            raise ApiError("INSPIRE_EMPTY", "看图灵感未产出任何卡片，请换一张更清晰的图重试")
        result = {
            "mode": "image",
            "source_image": image_url[:200],  # 不打印完整 base64，避免日志巨大
            "cards": {"visual": visual, "story": story, "mood": mood},
            "suggested_assets": [str(x)[:300] for x in (obj.get("suggested_assets") or [])][:8],
            "caution": [str(x)[:300] for x in (obj.get("caution") or [])][:8],
            "used": "ark-vision",
            "model": _extras_vision_model(),
            "temperature": 0.8,
        }
        result["gen_id"] = record_gen_history(
            "inspire_image",
            (visual[0].get("title") if visual else "") or "看图灵感",
            {"mode": "image", "has_image": True},
            result,
            result["model"],
        )
        return ok(result)

    # ----- 2. 从图到故事 (§6.2) -----
    @api.post("/creative/img2story")
    async def creative_img2story(req: Request):
        """body: { image_url } 或 multipart image 文件 → 4 区：人物/场景/钩子/分镜灵感。"""
        ctype = (req.headers.get("content-type") or "").lower()
        image_url = None
        if "multipart/form-data" in ctype:
            try:
                form = await req.form()
                f = form.get("image")
                if not f or not hasattr(f, "file"):
                    raise ApiError("NO_IMAGE", "请上传一张图（人物/场景/参考图都行）")
                fn = "%s_i2s.png" % uuid.uuid4().hex[:12]
                tmp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp", "rev")
                os.makedirs(tmp_dir, exist_ok=True)
                local_p = os.path.join(tmp_dir, fn)
                with open(local_p, "wb") as out:
                    out.write(f.file.read() if hasattr(f, "file") else f.read())
                image_url = _file_to_data_url(local_p)
            except ApiError:
                raise
            except Exception as e:
                raise ApiError("UPLOAD_FAIL", "图片读取失败：%s" % str(e)[:200])
        else:
            b = await req.json()
            image_url = (b.get("image_url") or "").strip()
            if not image_url:
                raise ApiError("NO_IMAGE", "请上传图片或提供 image_url")
            if not image_url.startswith("http") and not image_url.startswith("data:"):
                raise ApiError("BAD_IMAGE_URL", "仅支持 http(s) URL 或 multipart 上传")

        raw = _extras_chat_json(
            IMG2STORY_SYSTEM_PROMPT,
            "[从图到故事 §6.2] 请仔细观察参考图，严格按 System Prompt 输出 4 区："
            "人物小传 / 场景设定 / 剧情钩子 / 分镜灵感。",
            temperature=0.7,
            max_tokens=3000,
            image_url=image_url,
            llm_ctx={"kind": "story_from_image", "op_label": "从图到故事"},
        )
        if not raw:
            raise ApiError("I2S_FAIL", _extras_fail_hint("从图到故事失败", image=True))
        obj = _extras_extract_json(raw)
        if not obj:
            raise ApiError("I2S_BAD_JSON", "模型未返回合法 JSON：%s" % (raw or "")[:300])
        result = {
            "mode": "img2story",
            "source_image": image_url[:200],
            "character_brief": str(obj.get("character_brief") or "")[:1200],
            "scene_setup": str(obj.get("scene_setup") or "")[:1200],
            "plot_hook": [str(x)[:600] for x in (obj.get("plot_hook") or [])][:8],
            "shot_inspiration": _extras_norm_rows(obj, "shot_inspiration",
                {"beat": 60, "shot": 60, "camera": 200, "action": 600})[:6],
            "summary": str(obj.get("summary") or "")[:400],
            "used": "ark-vision",
            "model": _extras_vision_model(),
        }
        result["gen_id"] = record_gen_history(
            "img2story",
            result["summary"][:60] or result["character_brief"][:40] or "从图到故事",
            {"mode": "img2story", "has_image": True},
            result,
            result["model"],
        )
        return ok(result)

    # ----- 3. 剧情卡 → 剧本钩子入库（任务 1·下游落地） -----
    @api.post("/creative/hooks/save")
    async def creative_hooks_save(req: Request):
        b = await req.json()
        title = (b.get("title") or "").strip()
        if not title:
            raise ApiError("EMPTY_TITLE", "剧情卡标题不能为空")
        hook_id = uid()
        conn = get_conn()
        try:
            conn.execute(
                """INSERT INTO creative_hooks
                   (hook_id, project_id, title, characters, conflict, hook, source_items)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    hook_id,
                    b.get("project_id"),
                    title[:128],
                    str(b.get("characters") or "")[:600],
                    str(b.get("conflict") or "")[:600],
                    str(b.get("hook") or "")[:600],
                    json.dumps(b.get("source_items") or [], ensure_ascii=False)[:800],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return ok({"hook_id": hook_id, "title": title})

    @api.get("/creative/hooks/list")
    async def creative_hooks_list(project_id: str = "", limit: int = 50):
        conn = get_conn()
        try:
            if project_id:
                rows = fetch_all(
                    conn,
                    "SELECT * FROM creative_hooks WHERE project_id=? OR project_id IS NULL ORDER BY created_at DESC LIMIT ?",
                    (project_id, int(limit)),
                )
            else:
                rows = fetch_all(
                    conn,
                    "SELECT * FROM creative_hooks ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                )
            return ok({"hooks": [dict(r) for r in rows]})
        finally:
            conn.close()

    # ----- 4. 词条反推/润色产新词 → 审核待办队列（任务 4） -----
    @api.post("/creative/lex/submit")
    async def creative_lex_submit(req: Request):
        """图反推 / 润色产新词 / 灵感回流收录 的统一入口。

        M1-2（2026-09-09）：入队即做**导演预审**（规则层）：
          ① 查重 —— 与已入库 active 词条相似度 ≥0.9 → 建议驳回；
          ② 垃圾词规则 —— 超长 / 无中文 / 纯符号 → 建议驳回；
          ③ 缺 en —— 建议待定（提示补英文，否则无法通过入正式词库）。
        预审结论写 director_verdict / director_note / similar_word。
        """
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "词条中文名必填")
        en = (b.get("en") or "").strip()
        pending_id = uid()
        conn = get_conn()
        try:
            verdict, note, similar = _director_precheck(conn, zh, en)
            conn.execute(
                """INSERT INTO creative_lexicon_pending
                   (pending_id, zh, en, group_name, source, source_image,
                    confidence, similar_word, director_verdict, director_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pending_id,
                    zh[:200],
                    en[:300],
                    (b.get("group_name") or "")[:80],
                    (b.get("source") or "manual")[:60],  # reverse_image / polish_new / inspire_backflow / manual
                    (b.get("source_image") or "")[:600],
                    float(b.get("confidence") or 0.5),
                    (similar or b.get("similar_word") or "")[:120],
                    verdict,
                    note[:300],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return ok({"pending_id": pending_id, "status": "pending",
                   "director_verdict": verdict, "director_note": note})

    @api.get("/creative/lex/pending")
    async def creative_lex_pending(status: str = "pending", limit: int = 100, source: str = ""):
        conn = get_conn()
        try:
            sql = "SELECT * FROM creative_lexicon_pending WHERE 1=1"
            params = []
            if status and status != "all":
                sql += " AND status=?"
                params.append(status)
            if source:
                sql += " AND source=?"
                params.append(source)
            sql += " ORDER BY created_at DESC LIMIT ?"
            params.append(int(limit))
            rows = fetch_all(conn, sql, tuple(params))
            return ok({"items": [dict(r) for r in rows], "count": len(rows)})
        finally:
            conn.close()

    @api.get("/creative/lex/pending_count")
    async def creative_lex_pending_count():
        conn = get_conn()
        try:
            row = fetch_one(
                conn, "SELECT COUNT(*) AS c FROM creative_lexicon_pending WHERE status='pending'"
            )
            return ok({"count": row["c"] if row else 0})
        finally:
            conn.close()

    @api.post("/creative/lex/review")
    async def creative_lex_review(req: Request):
        """审核队列单条操作：approve 通过 / modify 修改后入 / reject 驳回 / personal 仅入个人词库。"""
        b = await req.json()
        pending_id = (b.get("pending_id") or "").strip()
        action = (b.get("action") or "").strip()
        if not pending_id or action not in ("approve", "modify", "reject", "personal"):
            raise ApiError("BAD_PARAMS", "pending_id 与 action(approve/modify/reject/personal) 必填")

        edits = b.get("edits") or {}
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT * FROM creative_lexicon_pending WHERE pending_id=?", (pending_id,))
            if not row:
                raise ApiError("NOT_FOUND", "审核记录不存在")
            if row["status"] not in ("pending",):
                raise ApiError("ALREADY_DONE", "该记录已处理（%s）" % row["status"])

            zh = (edits.get("zh") or row["zh"])[:200]
            en = (edits.get("en") or row["en"] or "")[:300]
            group_name = (edits.get("group_name") or row["group_name"] or "未分类")[:80]

            new_status = {
                "approve": "approved",
                "modify": "approved",
                "reject": "rejected",
                "personal": "personal",
            }[action]

            conn.execute(
                """UPDATE creative_lexicon_pending SET
                    zh=?, en=?, group_name=?,
                    status=?, reviewed_at=strftime('%s','now')
                   WHERE pending_id=?""",
                (zh, en, group_name, new_status, pending_id),
            )
            conn.commit()
        finally:
            conn.close()

        # 副作用放事务外：词条统计 / 个人词库 各自独立连接
        # 之前在主 conn 内再开子连接会与 WAL 写并发触发 "database is locked"。
        if new_status == "approved":
            # M1-2（2026-09-09）：审核通过 → **入正式词库** dictionary_tags。
            # 数据完整性铁律：zh/en/category/source 四字段缺一即拦截并明确报错，
            # 绝不允许静默写入半成品词条（下阶段检索会拿到没有 en 的残词条）。
            # 注意：主 conn 已在上面的 finally 里 close，此处必须**另开连接**
            # （与既有 _bump_word_stat / personal 写入同款写法，避免 WAL 写并发锁）。
            _tag_conn = get_conn()
            try:
                upsert_tag(
                    _tag_conn,
                    zh=zh,
                    en=en,
                    category=group_name,
                    group_name=group_name,
                    source=row["source"] or "手动",
                    note=(row["director_note"] or ""),
                )
            except ValueError as e:
                raise ApiError("BAD_PARAMS",
                               "入正式词库失败：%s（请先补全或改用『仅入我的词库』）" % e)
            finally:
                _tag_conn.close()
            try:
                _bump_word_stat(zh, en, group_name, add=0, adopt=1, success=0)
            except Exception:
                logger.exception('bump_word_stat fail (non-fatal)')
        elif new_status == "personal":
            try:
                _conn2 = get_conn()
                _conn2.execute(
                    """INSERT OR IGNORE INTO creative_lexicon_personal
                       (pid, zh, en, group_name, tags, source)
                       VALUES (?, ?, ?, ?, ?, 'pending_personal')""",
                    (uid(), zh, en, group_name, json.dumps(edits.get("tags") or [], ensure_ascii=False)[:200]),
                )
                _conn2.commit()
                _conn2.close()
            except Exception:
                logger.exception('insert personal from pending fail (non-fatal)')
        return ok({"pending_id": pending_id, "status": new_status, "action": action})

    @api.post("/creative/lex/recall")
    async def creative_lex_recall(req: Request):
        """灵感回流收录：把灵感卡里有价值的词条批量提交入审核队列。"""
        b = await req.json()
        items = b.get("items") or []
        if not isinstance(items, list) or not items:
            raise ApiError("EMPTY_ITEMS", "词条不能为空")
        ids = []
        conn = get_conn()
        try:
            for it in items[:20]:
                zh = (isinstance(it, dict) and it.get("zh") or "").strip()
                if not zh:
                    continue
                pid = uid()
                conn.execute(
                    """INSERT INTO creative_lexicon_pending
                       (pending_id, zh, en, group_name, source, confidence)
                       VALUES (?, ?, ?, ?, 'inspire_backflow', ?)""",
                    (
                        pid,
                        zh[:200],
                        str(isinstance(it, dict) and it.get("en") or "")[:300],
                        str(isinstance(it, dict) and it.get("group_name") or "灵感回流")[:80],
                        float(isinstance(it, dict) and it.get("confidence") or 0.6),
                    ),
                )
                ids.append(pid)
            conn.commit()
        finally:
            conn.close()
        return ok({"ids": ids, "count": len(ids)})

    # ----- 5. 我的词库（任务 7） -----
    @api.get("/creative/lex/personal")
    async def creative_lex_personal(limit: int = 200):
        conn = get_conn()
        try:
            rows = fetch_all(
                conn,
                "SELECT * FROM creative_lexicon_personal ORDER BY is_pinned DESC, created_at DESC LIMIT ?",
                (int(limit),),
            )
            return ok({"items": [dict(r) for r in rows], "count": len(rows)})
        finally:
            conn.close()

    @api.post("/creative/lex/personal_save")
    async def creative_lex_personal_save(req: Request):
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "中文名必填")
        en = (b.get("en") or "").strip()[:300]
        group_name = (b.get("group_name") or "我的词库")[:80]
        pid = uid()
        conn = get_conn()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO creative_lexicon_personal
                   (pid, zh, en, group_name, tags, is_pinned, source)
                   VALUES (?, ?, ?, ?, ?, 1, 'manual')""",
                (
                    pid,
                    zh[:200],
                    en,
                    group_name,
                    json.dumps(b.get("tags") or [], ensure_ascii=False)[:200],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return ok({"pid": pid, "zh": zh})

    @api.post("/creative/lex/personal_remove")
    async def creative_lex_personal_remove(req: Request):
        b = await req.json()
        pid = (b.get("pid") or "").strip()
        if not pid:
            raise ApiError("EMPTY_PID", "pid 必填")
        conn = get_conn()
        try:
            cur = conn.execute("DELETE FROM creative_lexicon_personal WHERE pid=?", (pid,))
            conn.commit()
            deleted = cur.rowcount
        finally:
            conn.close()
        return ok({"deleted": deleted})

    @api.post("/creative/lex/favorite_toggle")
    async def creative_lex_favorite_toggle(req: Request):
        """收藏词条（细粒度到词）：同 zh 不重复收藏；返回 toggle 后的状态。"""
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "中文名必填")
        en = (b.get("en") or "").strip()[:300]
        group_name = (b.get("group_name") or "")[:80]
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT fav_id FROM creative_word_favorites WHERE zh=?", (zh,))
            if row:
                conn.execute("DELETE FROM creative_word_favorites WHERE fav_id=?", (row["fav_id"],))
                conn.commit()
                return ok({"favored": False})
            fid = uid()
            conn.execute(
                """INSERT INTO creative_word_favorites (fav_id, zh, en, group_name)
                   VALUES (?, ?, ?, ?)""",
                (fid, zh, en, group_name),
            )
            conn.commit()
            return ok({"favored": True, "fav_id": fid})
        finally:
            conn.close()

    @api.get("/creative/lex/favorites")
    async def creative_lex_favorites(limit: int = 200):
        conn = get_conn()
        try:
            rows = fetch_all(
                conn,
                "SELECT * FROM creative_word_favorites ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            )
            return ok({"items": [dict(r) for r in rows], "count": len(rows)})
        finally:
            conn.close()

    # ----- 6. 词条使用统计上报（任务 5·成功加权） -----
    @api.post("/creative/word_stat")
    async def creative_word_stat(req: Request):
        """前端在「加入组合台 / 采纳 / 成功采纳出图」三个时机上报；
        后端按 hashkey 累加；前端在词典浏览时按 success_count 加权排序。"""
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "中文名必填")
        en = (b.get("en") or "").strip()
        group_name = (b.get("group_name") or "").strip()
        kind = (b.get("kind") or "add").strip()  # add / adopt / success
        delta = {"add": 1, "adopt": 5, "success": 10}.get(kind, 1)
        add_n = delta if kind == "add" else 0
        adopt_n = delta if kind == "adopt" else 0
        success_n = delta if kind == "success" else 0
        _bump_word_stat(zh, en, group_name, add=add_n, adopt=adopt_n, success=success_n)
        return ok({"recorded": kind, "hashkey": _word_hash(zh, en, group_name)})

    @api.get("/creative/word_stats")
    async def creative_word_stats(limit: int = 50):
        """返回词条使用排行（前端加权排序用）：按 success_count*10 + adopt_count*3 + add_count DESC。"""
        conn = get_conn()
        try:
            rows = fetch_all(
                conn,
                """SELECT zh, en, group_name, add_count, adopt_count, success_count,
                          (success_count*10 + adopt_count*3 + add_count) AS score
                   FROM creative_word_stats
                   ORDER BY score DESC, last_used_at DESC
                   LIMIT ?""",
                (int(limit),),
            )
            return ok({"items": [dict(r) for r in rows]})
        finally:
            conn.close()

    # ----- 7. 导演 Agent 协同（任务 6） -----
    @api.post("/creative/director_check")
    async def creative_director_check(req: Request):
        """生成前冲突检查：词条组合 → 风险诊断。纯本地规则判断，无外部依赖。"""
        b = await req.json()
        items = b.get("items") or []
        if not isinstance(items, list):
            raise ApiError("BAD_ITEMS", "items 必须是列表")
        issues = []
        pos = [i for i in items if not (isinstance(i, dict) and i.get("neg"))]
        neg = [i for i in items if isinstance(i, dict) and i.get("neg")]
        # 规则 1：词条 > 60 容易稀释权重
        if len(pos) > 60:
            issues.append({"level": "warn", "msg": "正面词条 %d 个过多（建议 30-60），模型注意力被稀释" % len(pos)})
        # 规则 2：正面 < 3 信息少
        if pos and len(pos) < 3:
            issues.append({"level": "hint", "msg": "正面词条仅 %d 个，画面约束太少可能出图不稳" % len(pos)})
        # 规则 3：负面数量 > 正面
        if neg and len(neg) > len(pos):
            issues.append({"level": "warn", "msg": "负面词（%d）多于正面词（%d），建议清理或合并" % (len(neg), len(pos))})
        # 规则 4：检测「写实 + 二次元」等明显冲突对
        clash_pairs = {
            ("写实", "二次元"): "写实与二次元风格冲突，二选一",
            ("电影感", "卡通"): "电影感与卡通风格冲突",
            ("夜景", "暖色调"): "夜景通常偏冷色调，与暖色调冲突",
            ("赛博朋克", "古风"): "赛博朋克与古风冲突",
        }
        pos_str = " ".join(str(i.get("zh") or "") for i in pos if isinstance(i, dict))
        for (a, b2), msg in clash_pairs.items():
            if a in pos_str and b2 in pos_str:
                issues.append({"level": "warn", "msg": msg})
        # 规则 5：检测「8K + 写实」等常见组合良好
        if "8K超清" in pos_str or "4K高清" in pos_str:
            issues.append({"level": "hint", "msg": "已含 8K/4K 画质词，建议也加 '极致细节' 才稳"})
        return ok({"issues": issues, "passed": len([i for i in issues if i.get("level") == "warn"]) == 0})

    @api.post("/creative/director_eval")
    async def creative_director_eval(req: Request):
        """生成后点评：用户报告采纳偏好，存 creative_adoptions（任务 6·采纳偏好）。"""
        b = await req.json()
        # 注意：`b.get("card_json") or {}` 会把缺失值补成 {}，isinstance 判定恒为 True，
        # 导致 and 短路、空请求绕过校验直接落库（曾真实写入空 adoption 记录）。
        # 必须先取原值判类型，再单独判标题是否为空。
        card_json = b.get("card_json")
        card_title = (b.get("card_title") or "").strip()
        if not isinstance(card_json, dict) and not card_title:
            raise ApiError("EMPTY_CARD", "card_json 或 card_title 必填")
        adopt_id = uid()
        conn = get_conn()
        try:
            conn.execute(
                """INSERT INTO creative_adoptions
                   (adopt_id, card_type, card_title, card_json, source_items, action, project_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    adopt_id,
                    (b.get("card_type") or "unknown")[:40],
                    (b.get("card_title") or "")[:120],
                    json.dumps(b.get("card_json") or {}, ensure_ascii=False)[:1200],
                    json.dumps(b.get("source_items") or [], ensure_ascii=False)[:600],
                    (b.get("action") or "adopt")[:40],  # adopt / save_as_hook / reject / redo
                    (b.get("project_id") or "")[:80],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return ok({"adopt_id": adopt_id})

    @api.get("/creative/adoptions/recent")
    async def creative_adoptions_recent(limit: int = 20):
        conn = get_conn()
        try:
            rows = fetch_all(
                conn,
                "SELECT * FROM creative_adoptions ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            )
            return ok({"items": [dict(r) for r in rows]})
        finally:
            conn.close()

    # ----- 8. 生成历史（2026-09-05）：每次生成不论采纳与否都落库，前端查看/载入复用/删除 -----
    @api.get("/creative/gen_history")
    async def creative_gen_history_list(kind: str = "", limit: int = 50, offset: int = 0):
        limit = max(1, min(int(limit or 50), 200))
        offset = max(0, int(offset or 0))
        where = "WHERE kind=?" if kind else ""
        params = [kind] if kind else []
        conn = get_conn()
        try:
            total = (fetch_one(
                conn,
                "SELECT COUNT(*) AS c FROM creative_gen_history " + where,
                params,
            ) or {}).get("c", 0)
            rows = fetch_all(
                conn,
                "SELECT gen_id, kind, title, input_json, result_json, model, created_at "
                "FROM creative_gen_history " + where
                + " ORDER BY created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            )
        finally:
            conn.close()
        items = []
        for r in rows:
            try:
                result = json.loads(r["result_json"] or "{}")
            except Exception:
                result = {}
            try:
                inp = json.loads(r["input_json"] or "{}")
            except Exception:
                inp = {}
            items.append({
                "gen_id": r["gen_id"],
                "kind": r["kind"],
                "title": r["title"] or "",
                "input": inp,
                "result": result,
                "model": r["model"] or "",
                "created_at": r["created_at"],
            })
        return ok({"items": items, "total": int(total), "limit": limit, "offset": offset})

    @api.delete("/creative/gen_history/{gen_id}")
    async def creative_gen_history_delete(gen_id: str):
        """删除单条生成历史。幂等：不存在的 id 返回 deleted=0，不报错。"""
        conn = get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM creative_gen_history WHERE gen_id=?", (gen_id,))
            conn.commit()
            return ok({"gen_id": gen_id, "deleted": cur.rowcount})
        finally:
            conn.close()

    # ----- 9. 词库检索（M1-1，2026-09-09）：本地索引检索，返回精炼词条 -----
    # 依据《灵感创作模块·开发手册》§4 功能 M1-1。
    # 铁律：词库总量不影响响应 token —— 检索在本地索引完成，只回 top_k 条精炼词条。
    @api.post("/creative/dictionary/search")
    async def creative_dictionary_search(req: Request):
        """body: { query, category?, top_k? } → { items:[{tag_id,zh,en,category,hit_score,is_starred}] }"""
        b = await req.json()
        q = (b.get("query") or "").strip()
        if not q:
            raise ApiError("BAD_PARAMS", "query 必填")
        category = (b.get("category") or "").strip() or None
        try:
            top_k = int(b.get("top_k") or 8)
        except (TypeError, ValueError):
            top_k = 8
        conn = get_conn()
        try:
            items = search_dictionary(q, category=category, top_k=top_k, conn=conn)
        finally:
            conn.close()
        # 【必须】精炼格式：不回 note/is_hot 等元数据（控 token）
        return ok({"items": items, "count": len(items), "query": q, "top_k": top_k})

    @api.get("/creative/dictionary/stats")
    async def creative_dictionary_stats():
        """词库统计：总量 / active / 域数 / 已索引数（自检与前端展示用）。"""
        conn = get_conn()
        try:
            return ok(get_stats(conn))
        finally:
            conn.close()

    @api.post("/creative/dictionary/reload")
    async def creative_dictionary_reload():
        """重新灌库 + 重建内存索引（词条批量入库/审核通过后调用），幂等。"""
        conn = get_conn()
        try:
            ensure_tables(conn)
            seeded = seed_from_lexicon(conn)
            idx = build_index(conn)
        finally:
            conn.close()
        return ok({"seeded": seeded, "indexed": len(idx.get("tags") or [])})

    # ----- 10. 词条入正式词库 + 查重（M1-2）-----
    # 复用既有审核队列 creative_lexicon_pending；审核通过后才调用本端点入 dictionary_tags。
    @api.post("/creative/dictionary/upsert")
    async def creative_dictionary_upsert(req: Request):
        """审核通过 → 入正式词库。四字段必填 zh/en/category/source（数据完整性铁律）。"""
        b = await req.json()
        conn = get_conn()
        try:
            try:
                tag_id = upsert_tag(
                    conn,
                    zh=(b.get("zh") or "").strip(),
                    en=(b.get("en") or "").strip(),
                    category=(b.get("category") or "").strip(),
                    group_name=(b.get("group_name") or "").strip(),
                    source=(b.get("source") or "手动").strip(),
                    weight=b.get("weight") or 1.0,
                    note=(b.get("note") or "").strip(),
                )
            except ValueError as e:
                raise ApiError("BAD_PARAMS", str(e))
        finally:
            conn.close()
        return ok({"tag_id": tag_id})

    @api.post("/creative/dictionary/similar")
    async def creative_dictionary_similar(req: Request):
        """查重：与现有 active 词条比对，返回相似度 ≥threshold 的列表（导演预审用）。"""
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "词条中文名必填")
        try:
            threshold = float(b.get("threshold") or 0.9)
        except (TypeError, ValueError):
            threshold = 0.9
        conn = get_conn()
        try:
            pairs = find_similar(
                conn, zh, (b.get("en") or "").strip(), threshold=threshold)
        finally:
            conn.close()
        return ok({"items": [{"tag": t, "score": s} for t, s in pairs],
                   "threshold": threshold, "count": len(pairs)})

    # ----- 11. 创作会话（M2-1 / M3-2）：一次主题创作 = 一个会话 -----
    from creative import sessions as SESS
    from creative import agent as CA
    from creative import collector as CL, recipe as RC, director as DR

    @api.post("/creative/session/create")
    async def creative_session_create(req: Request):
        """新建会话（草稿态）。body: { title?, mode?, input? }"""
        b = await req.json()
        conn = get_conn()
        try:
            s = SESS.create_session(conn, title=b.get("title"),
                                  mode=b.get("mode"), input_data=b.get("input"))
        finally:
            conn.close()
        return ok({"session": s})

    @api.get("/creative/session/list")
    async def creative_session_list(status: str = "", limit: int = 50, offset: int = 0):
        """会话列表（按更新时间倒序）。"""
        conn = get_conn()
        try:
            items = SESS.list_sessions(conn, status=status or None,
                                     limit=limit, offset=offset)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.get("/creative/session/{session_id}")
    async def creative_session_get(session_id: str):
        """会话详情：含 nodes / records / outputs（整区加载，刷新不丢）。"""
        conn = get_conn()
        try:
            s = SESS.get_session(conn, session_id)
        finally:
            conn.close()
        if not s:
            raise ApiError("NOT_FOUND", "会话不存在")
        return ok({"session": s})

    @api.patch("/creative/session/{session_id}")
    async def creative_session_patch(session_id: str, req: Request):
        """重命名 / 归档 / 改模式。body: { title?, status?, mode? }"""
        b = await req.json()
        if not b:
            raise ApiError("BAD_PARAMS", "无更新内容")
        conn = get_conn()
        try:
            try:
                s = SESS.update_session(conn, session_id,
                                      title=b.get("title"),
                                      status=b.get("status"),
                                      mode=b.get("mode"))
            except ValueError as e:
                raise ApiError("INVALID_ACTION", str(e))
        finally:
            conn.close()
        if not s:
            raise ApiError("NOT_FOUND", "会话不存在")
        return ok({"session": s})

    @api.delete("/creative/session/{session_id}")
    async def creative_session_delete(session_id: str):
        """删除会话（含节点/记录/成品）。幂等：不存在返回 deleted=0。"""
        conn = get_conn()
        try:
            n = SESS.delete_session(conn, session_id)
        finally:
            conn.close()
        return ok({"session_id": session_id, "deleted": n})

    @api.get("/creative/session/{session_id}/export")
    async def creative_session_export(session_id: str):
        """导出会话全过程（含节点/记录/成品），可直接存为 JSON。"""
        conn = get_conn()
        try:
            s = SESS.export_session(conn, session_id)
        finally:
            conn.close()
        if not s:
            raise ApiError("NOT_FOUND", "会话不存在")
        return ok({"session": s})

    @api.post("/creative/session/{session_id}/start")
    async def creative_session_start(session_id: str, req: Request):
        """启动创作（后台线程跑，立即返回；进度经 WS creative:{session_id} 推送）。

        body: { mode?: 主题|看图|自由, text?, image_url? }
        空输入 + 非自由模式 → 400（手册 2.1：提示"请输入主题或拖入图片"）。
        """
        b = await req.json()
        mode = (b.get("mode") or "主题").strip()
        text = (b.get("text") or "").strip()
        if not text and mode != "自由":
            raise ApiError("BAD_PARAMS", "请输入创作主题或拖入图片")

        conn = get_conn()
        try:
            s = SESS.get_session(conn, session_id)
            if not s:
                raise ApiError("NOT_FOUND", "会话不存在")
            # 注意：input 已在 create_session 时写入（update_session 不接受 input 参数），
            # 此处仅更新 mode（start 后对 input 的修改不回写，避免覆盖用户原始主题）。
            # role_id：会话级角色绑定（M1 多角色库 → 创作链路按它拼 system prompt）。
            SESS.update_session(conn, session_id, mode=mode,
                                role_id=(b.get("role_id") or "").strip() or None)
        finally:
            conn.close()

        CA.run_creation_async(session_id, mode=mode,
                              input_data={"text": text,
                                          "image_url": b.get("image_url") or ""},
                              stream=bool(b.get("stream")),
                              model=(b.get("model") or "").strip() or None)
        return ok({"session_id": session_id, "status": "进行中", "started": True})

    @api.post("/creative/session/{session_id}/refine")
    async def creative_session_refine(session_id: str, req: Request):
        """多轮迭代·追问润色（方案 B）：在同一会话内基于上一轮上下文再跑一轮。

        body: { text: "把头发改成红色" }
        与 /start 的区别：不重跑主题输入与意图解析，直接续写 agent 工作记忆
        （ctx_json），新一轮节点/记录带 round_no 追加，历史轮次可切回看。

        前置：会话存在、状态为「已完成」或「中断」、轮次未达上限。
        """
        b = await req.json()
        text = (b.get("text") or "").strip()
        if not text:
            raise ApiError("BAD_PARAMS", "请输入追问内容")
        # 手册 §6.6：达轮次上限时，前端「仍要追问」按钮带 force=true 显式覆盖硬上限
        force = bool(b.get("force"))
        conn = get_conn()
        try:
            ok_refine, reason = CA.can_refine(conn, session_id, force=force)
            if not ok_refine:
                # 区分三类拒绝原因，便于前端精确提示（错误码已登记，不会静默 500）
                if "进行中" in reason:
                    raise ApiError("SESSION_RUNNING", reason)
                if "轮次上限" in reason:
                    raise ApiError("REFINE_LIMIT", reason)
                if "会话不存在" in reason:
                    raise ApiError("NOT_FOUND", reason)
                raise ApiError("SESSION_NOT_DONE", reason)
            SESS.update_session(conn, session_id, status=SESS.STATUS_RUNNING)
        finally:
            conn.close()

        CA.run_refine_async(session_id, text, stream=bool(b.get("stream")),
                            model=(b.get("model") or "").strip() or None)
        return ok({"session_id": session_id, "status": "进行中", "started": True})

    @api.post("/creative/session/{session_id}/stop")
    async def creative_session_stop(session_id: str):
        """[⏹停止]：中断创作，已完成的节点/记录保留，状态标"中断"（手册 10.1①）。"""
        CA.request_stop(session_id)
        conn = get_conn()
        try:
            s = SESS.update_session(conn, session_id, status=SESS.STATUS_ABORTED)
        finally:
            conn.close()
        if not s:
            raise ApiError("NOT_FOUND", "会话不存在")
        return ok({"session_id": session_id, "status": SESS.STATUS_ABORTED})

    # ----- 12b. 成品文件实体（Phase 3：生成结果存为文件；Markdown 主文件 + JSON 原始）-----
    @api.get("/creative/session/{session_id}/output/{oid}/file")
    async def creative_output_file(session_id: str, oid: str, fmt: str = "md"):
        """取回成品文件实体。fmt=md（默认，Markdown 人读）/ fmt=json（原始结构化）。

        文件不存在 → NOT_FOUND（不回落 500）；Markdown 缺失时用 JSON 即时渲染（兼容旧记录）。
        """
        if (fmt or "md").lower() == "json":
            data = SESS.read_output_file(session_id, oid)
            if data is None:
                raise ApiError("NOT_FOUND", "成品文件不存在或尚未生成")
            from fastapi.responses import JSONResponse
            return JSONResponse(content=data, headers={
                "Content-Disposition": 'attachment; filename="%s.json"' % oid})
        md = SESS.read_output_md(session_id, oid)
        if md is None:
            raise ApiError("NOT_FOUND", "成品文件不存在或尚未生成")
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(md, media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": 'attachment; filename="%s.md"' % oid})

    # ----- 12c. 本会话激活技能（Phase 4：技能加载，叠加层）-----
    @api.post("/creative/session/{session_id}/activate-skill")
    async def creative_session_activate_skill(session_id: str, req: Request):
        """本会话「激活/取消激活」一个技能（叠加层，独立于角色静态 skills_json）。

        body: { skill_id, active: bool }
        仅把 skill_id 写进会话 activated_skills 列表；真正消费在 /start 时注入 system prompt。
        """
        b = await req.json()
        skill_id = (b.get("skill_id") or "").strip()
        active = bool(b.get("active"))
        if not skill_id:
            raise ApiError("BAD_PARAMS", "skill_id 必填")
        conn = get_conn()
        try:
            s = SESS.get_session_row(conn, session_id)
            if not s:
                raise ApiError("NOT_FOUND", "会话不存在")
            cur = SESS._safe_json(s.get("activated_skills")) or []
            if active:
                if skill_id not in cur:
                    cur.append(skill_id)
            else:
                cur = [x for x in cur if x != skill_id]
            SESS.update_session(conn, session_id, activated_skills=cur)
        finally:
            conn.close()
        return ok({"session_id": session_id, "activated_skills": cur})

    # ----- 13. 灵感收藏 + 落入项目（M4-1）-----
    @api.post("/creative/collection")
    async def creative_collection_create(req: Request):
        b = await req.json()
        session_id = (b.get("session_id") or "").strip()
        item_type = (b.get("item_type") or "").strip()
        content = b.get("content") or {}
        origin_tags = b.get("origin_tags") or []
        if not item_type:
            raise ApiError("BAD_PARAMS", "item_type 必填")
        conn = get_conn()
        try:
            try:
                item_id = CL.collect_item(conn, session_id, item_type, content, origin_tags)
            except ValueError as e:
                raise ApiError("BAD_PARAMS", str(e))
        finally:
            conn.close()
        return ok({"item_id": item_id})

    @api.get("/creative/collection")
    async def creative_collection_list(item_type: str = "", limit: int = 100, offset: int = 0):
        conn = get_conn()
        try:
            items = CL.list_collection(conn, item_type=item_type or None, limit=limit, offset=offset)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.post("/creative/collection/{item_id}/fall")
    async def creative_collection_fall(item_id: str, req: Request):
        b = await req.json()
        project_id = (b.get("project_id") or "").strip()
        purpose = (b.get("purpose") or "").strip()
        if not project_id:
            raise ApiError("BAD_PARAMS", "project_id 必填")
        conn = get_conn()
        try:
            r = CL.fall_into_project(conn, item_id, project_id, purpose)
        finally:
            conn.close()
        if not r:
            raise ApiError("NOT_FOUND", "收藏项不存在")
        return ok(r)

    @api.delete("/creative/collection/{item_id}")
    async def creative_collection_delete(item_id: str):
        conn = get_conn()
        try:
            CL.delete_collection_item(conn, item_id)
        finally:
            conn.close()
        return ok({"item_id": item_id, "deleted": True})

    # ----- 14. 我的配方（M4-1 user_recipes）-----
    @api.post("/creative/recipe")
    async def creative_recipe_save(req: Request):
        b = await req.json()
        name = (b.get("name") or "").strip()
        if not name:
            raise ApiError("EMPTY_TITLE", "配方名称必填")
        conn = get_conn()
        try:
            rid = RC.save_recipe(conn, name, tag_ids=b.get("tag_ids") or [],
                                 note=b.get("note") or "", user_id=b.get("user_id"))
        finally:
            conn.close()
        return ok({"recipe_id": rid})

    @api.get("/creative/recipe")
    async def creative_recipe_list(limit: int = 100, offset: int = 0):
        conn = get_conn()
        try:
            items = RC.list_recipes(conn, limit=limit, offset=offset)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.delete("/creative/recipe/{rid}")
    async def creative_recipe_delete(rid: str):
        conn = get_conn()
        try:
            RC.delete_recipe(conn, rid)
        finally:
            conn.close()
        return ok({"recipe_id": rid, "deleted": True})

    # ----- 15. 导演监督（M4-2）-----
    @api.post("/creative/session/{session_id}/director-review")
    async def creative_director_review(session_id: str):
        conn = get_conn()
        try:
            r = DR.director_review_creation(conn, session_id)
        finally:
            conn.close()
        if r.get("verdict") == "error":
            raise ApiError("NOT_FOUND", "；".join(r.get("issues", [])))
        return ok(r)

    # ----- 12. 左侧词库联动：词条变更节点 + 缺词载入（M3-1）-----
    @api.post("/creative/session/{session_id}/tag_change")
    async def creative_session_tag_change(session_id: str, req: Request):
        """用户加/删词条 → **只记一条"词条变更"节点**，不触发就地重跑（决策③）。

        body: { added?: [词条], removed?: [词条] }
        """
        b = await req.json()
        added = b.get("added") or []
        removed = b.get("removed") or []
        if not added and not removed:
            raise ApiError("BAD_PARAMS", "无变更内容")
        conn = get_conn()
        try:
            s = SESS.get_session(conn, session_id)
            if not s:
                raise ApiError("NOT_FOUND", "会话不存在")
            node = SESS.add_node(
                conn, session_id, "词条变更",
                title="词条变更（+%d / -%d）" % (len(added), len(removed)),
                status="完成",
                content={"added": added, "removed": removed,
                         "hint": "当前版本不可从该节点重跑，可在[新创作]中带入此词条组合重新生成"})
            from creative import stream as CST
            CST.publish_node_update(session_id, node)
        finally:
            conn.close()
        return ok({"node": node})

    @api.post("/creative/session/missing/submit")
    async def creative_missing_submit(req: Request):
        """缺词建议 [载入] → 进审核待办（词库自我进化唯一入口，手册 M1-2）。

        body: { zh, en?, category?, reason?, session_id?, confidence? }
        """
        b = await req.json()
        zh = (b.get("zh") or "").strip()
        if not zh:
            raise ApiError("EMPTY_ZH", "缺词中文名必填")
        conn = get_conn()
        try:
            from db import uid as _uid
            pid = _uid()
            verdict, note, similar = _director_precheck(
                conn, zh, (b.get("en") or "").strip())
            conn.execute(
                """INSERT INTO creative_lexicon_pending
                   (pending_id, zh, en, group_name, source, confidence,
                    similar_word, director_verdict, director_note)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (pid, zh[:200], (b.get("en") or "")[:300],
                 (b.get("category") or "")[:80],
                 "创作发现",
                 float(b.get("confidence") or 0.8),
                 similar[:120], verdict, note[:300]))
            conn.commit()
        finally:
            conn.close()
        return ok({"pending_id": pid, "status": "pending",
                   "director_verdict": verdict, "director_note": note})

    # ----- 13. 成品保存（M3-1 成品区「送文生图」回写）-----
    @api.post("/creative/session/{session_id}/output")
    async def creative_session_save_output(session_id: str, req: Request):
        """保存成品（送文生图生成后回写 / 手动收藏出图）。

        body: { image_url, variant?: 主图|A|B|C, params?: {...} }
        会话内按 variant+seq 形成出图历史（多轮迭代可切回看）。
        """
        b = await req.json()
        # 允许空 image_url：成品区「送文生图 / 重新生成(换seed)」先把提示词卡片
        # 落库（会话内出图历史），真实图由文生图管线回填；不可因缺图阻塞存卡。
        image_url = (b.get("image_url") or "").strip()
        conn = get_conn()
        try:
            s = SESS.get_session(conn, session_id)
            if not s:
                raise ApiError("NOT_FOUND", "会话不存在")
            o = SESS.add_output(conn, session_id, image_url,
                              variant=(b.get("variant") or "主图"),
                              params=b.get("params") or {})
        finally:
            conn.close()
        return ok({"output": o})

    # ----- 16. 角色系统（M1：角色卡重做 + 多角色库）-----
    from creative import roles as CR

    @api.get("/creative/roles")
    async def creative_roles_list():
        """角色列表（内置在前，用户自建在后）。"""
        conn = get_conn()
        try:
            items = CR.list_roles(conn)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.post("/creative/roles")
    async def creative_roles_create(req: Request):
        """新建用户角色。body: {name, system_prompt, avatar?, scope?, rules?, tools?}"""
        b = await req.json()
        conn = get_conn()
        try:
            try:
                role = CR.create_role(conn, b)
            except ValueError as e:
                raise ApiError("MISSING_FIELD", "缺少必填字段：%s" % e)
        finally:
            conn.close()
        return ok({"role": role})

    @api.get("/creative/roles/{role_id}")
    async def creative_roles_get(role_id: str):
        conn = get_conn()
        try:
            role = CR.get_role(conn, role_id)
        finally:
            conn.close()
        if not role:
            raise ApiError("ROLE_NOT_FOUND", "角色不存在")
        return ok({"role": role})

    @api.put("/creative/roles/{role_id}")
    async def creative_roles_update(role_id: str, req: Request):
        """更新角色（内置角色仅可改 system_prompt / rules / avatar）。"""
        b = await req.json()
        conn = get_conn()
        try:
            role = CR.update_role(conn, role_id, b)
        finally:
            conn.close()
        if not role:
            raise ApiError("ROLE_NOT_FOUND", "角色不存在")
        return ok({"role": role})

    @api.delete("/creative/roles/{role_id}")
    async def creative_roles_delete(role_id: str):
        conn = get_conn()
        try:
            role = CR.get_role(conn, role_id)
            if not role:
                raise ApiError("ROLE_NOT_FOUND", "角色不存在")
            if role.get("builtin"):
                raise ApiError("ROLE_BUILTIN_IMMUTABLE",
                               "内置角色不可删除，但可修改其提示词与准则")
            n = CR.delete_role(conn, role_id)
        finally:
            conn.close()
        return ok({"role_id": role_id, "deleted": n})

    @api.post("/creative/roles/{role_id}/preview")
    async def creative_roles_preview(role_id: str, req: Request):
        """试运行：用该角色的 system_prompt 模拟角色，对测试主题生成回复。"""
        b = await req.json()
        topic = b.get("topic") or ""
        conn = get_conn()
        try:
            try:
                res = CR.preview_role(conn, role_id, topic)
            except KeyError:
                raise ApiError("ROLE_NOT_FOUND", "角色不存在")
            except ValueError as e:
                raise ApiError("BAD_PARAMS", "缺少必填字段：%s" % e)
            except RuntimeError as e:
                logger.warning("[roles] preview failed: %s", str(e)[:200])
                raise ApiError("AI_UNAVAILABLE", "模型调用失败：%s" % str(e)[:200])
        finally:
            conn.close()
        return ok(res)

    # ----- 17. 技能系统（M2：Skills 体系）-----
    from creative import skills as CS

    @api.get("/creative/skills")
    async def creative_skills_list():
        """技能注册表（内置在前，用户自建在后）。"""
        conn = get_conn()
        try:
            items = CS.list_skills(conn)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.post("/creative/skills")
    async def creative_skills_create(req: Request):
        """新建用户技能。body: {name?, desc?, tools?, system_extra?, scopes?, bundle_b64?, filename?}

        支持标准 Agent Skills 包导入：bundle_b64 为 .zip / .skill（或单文件 SKILL.md）
        的原始字节，整包落盘到 data/creative_skills/<skill_id>/。若包内含 SKILL.md，
        自动解析其 frontmatter（name/description/scopes/display_name）与正文（system_extra）
        填充技能元数据，无需在请求体重复填写——符合「标准可导入 Skills 文件」规范。
        无 SKILL.md 时回退为纯元数据技能（name 必填）。
        """
        b = await req.json()
        conn = get_conn()
        try:
            skill_data = {
                "name": (b.get("name") or "").strip(),
                "desc": (b.get("desc") or "").strip(),
                "tools": b.get("tools") or [],
                "scopes": b.get("scopes") or [],
                "system_extra": (b.get("system_extra") or "").strip(),
            }
            bundle_b64 = b.get("bundle_b64")
            filename = b.get("filename")
            bundle_path = None
            if bundle_b64:
                try:
                    raw = base64.b64decode(bundle_b64)
                except Exception:
                    raise ApiError("SKILL_BUNDLE_INVALID", "技能包数据无法解码（非合法 base64）")
                skill_id = "cs_" + uuid.uuid4().hex[:16]
                bundle_path = CS.save_skill_bundle(skill_id, raw, filename)
                if bundle_path:
                    md_path = CS.read_bundle_resource(bundle_path, "SKILL.md")
                    if md_path:
                        try:
                            with open(md_path, "r", encoding="utf-8") as f:
                                md_text = f.read()
                            parsed = CS.SKILL_MD.parse_skill_md(md_text)
                        except Exception:
                            parsed = None
                        if parsed and (parsed.get("display_name") or parsed.get("name")
                                       or parsed.get("description")):
                            # 标准 SKILL.md：以其元数据为准（请求体仅作回退）
                            skill_data["name"] = (parsed.get("display_name")
                                                  or parsed.get("name") or "").strip()
                            skill_data["desc"] = (parsed.get("description") or "").strip()
                            skill_data["scopes"] = parsed.get("scopes") or []
                            skill_data["system_extra"] = parsed.get("body") or ""
            if not skill_data["name"]:
                raise ApiError("MISSING_FIELD", "缺少技能名称（name）")
            if bundle_path:
                skill = CS.create_skill(conn, skill_data, bundle_path=bundle_path)
            else:
                skill = CS.create_skill(conn, skill_data)
            skill["bundle_path"] = bundle_path
        except ValueError as e:
            if str(e) == "name_dup":
                raise ApiError("SKILL_NAME_DUP", "技能名称已存在")
            raise ApiError("MISSING_FIELD", "缺少必填字段：name")
        finally:
            conn.close()
        return ok({"skill": skill})

    @api.get("/creative/skills/{skill_id}/resources")
    async def creative_skills_resources(skill_id: str):
        """列出技能落盘包内文件（按需读取 references 等资源的目录清单）。"""
        conn = get_conn()
        try:
            items = CS.list_skill_resources(conn, skill_id)
        finally:
            conn.close()
        return ok({"skill_id": skill_id, "resources": items, "count": len(items)})

    @api.get("/creative/skills/{skill_id}/resource")
    async def creative_skills_resource(skill_id: str, path: str = ""):
        """按需读取技能 bundle 内某个资源文件。query: path=相对路径（如 references/foo.md）。

        返回 { name, size, content_b64 }；越界/不存在返回 NOT_FOUND。
        """
        conn = get_conn()
        try:
            target = CS.read_skill_resource(conn, skill_id, path)
            if not target:
                raise ApiError("SKILL_RESOURCE_NOT_FOUND", "资源不存在或越界：%s" % path)
            try:
                with open(target, "rb") as f:
                    data = f.read()
            except Exception:
                raise ApiError("SKILL_RESOURCE_NOT_FOUND", "资源读取失败：%s" % path)
        finally:
            conn.close()
        return ok({
            "skill_id": skill_id,
            "name": os.path.basename(target),
            "path": path,
            "size": len(data),
            "content_b64": base64.b64encode(data).decode("ascii"),
        })

    @api.get("/creative/skills/{skill_id}/export")
    async def creative_skills_export(skill_id: str):
        """导出标准 Agent Skills 包（.skill 即 ZIP）：整目录或重建的 SKILL.md 打包下载。"""
        conn = get_conn()
        try:
            zip_bytes = CS.export_skill_bundle_zip(conn, skill_id)
            if not zip_bytes:
                raise ApiError("SKILL_NOT_FOUND", "技能不存在")
        finally:
            conn.close()
        return StreamingResponse(
            io.BytesIO(zip_bytes),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="%s.skill"' % skill_id},
        )

    @api.delete("/creative/skills/{skill_id}")
    async def creative_skills_delete(skill_id: str):
        """删除用户自建技能（内置不可删，不存在报 NOT_FOUND）。"""
        conn = get_conn()
        try:
            s = CS.get_skill(conn, skill_id)
            if not s:
                raise ApiError("SKILL_NOT_FOUND", "技能不存在")
            if s.get("builtin"):
                raise ApiError("SKILL_BUILTIN_IMMUTABLE", "内置技能不可删除")
            n = CS.delete_skill(conn, skill_id)
        finally:
            conn.close()
        return ok({"deleted": n})

    @api.put("/creative/roles/{role_id}/skills")
    async def creative_roles_set_skills(role_id: str, req: Request):
        """更新角色挂载的技能列表。body: {skills: [skill_id, ...]}"""
        b = await req.json()
        skills = b.get("skills") or []
        if not isinstance(skills, list):
            skills = [skills]
        conn = get_conn()
        try:
            ok_valid, missing = CS.validate_skill_ids(conn, skills)
            if not ok_valid:
                raise ApiError("SKILL_ID_INVALID", "引用的技能不存在：" + ",".join(missing))
            role = CR.update_role(conn, role_id, {"skills": skills})
            if not role:
                raise ApiError("ROLE_NOT_FOUND", "角色不存在")
        finally:
            conn.close()
        return ok({"role": role})

    # ----- 18. MCP 集成（M3：角色可挂外部工具协议）-----
    from creative import mcp as CM
    from creative.mcp import MCPOfflineError

    @api.get("/creative/mcp/servers")
    async def creative_mcp_list():
        """MCP 服务注册表（含探活状态与工具清单缓存）。"""
        conn = get_conn()
        try:
            items = CM.list_servers(conn)
        finally:
            conn.close()
        return ok({"items": items, "count": len(items)})

    @api.post("/creative/mcp/servers")
    async def creative_mcp_create(req: Request):
        """注册 MCP 服务。body: {name, transport, endpoint?, command?, args?, env?, auth?, note?}"""
        b = await req.json()
        conn = get_conn()
        try:
            server = CM.register_server(conn, b)
        except ValueError as e:
            if str(e) == "name_dup":
                raise ApiError("MCP_NAME_DUP", "MCP 服务名称已存在")
            raise ApiError("MCP_REGISTER_INVALID", "注册参数不完整或非法：%s" % e)
        finally:
            conn.close()
        return ok({"server": server})

    @api.delete("/creative/mcp/servers/{server_id}")
    async def creative_mcp_delete(server_id: str):
        """注销 MCP 服务。"""
        conn = get_conn()
        try:
            s = CM.get_server(conn, server_id)
            if not s:
                raise ApiError("MCP_NOT_FOUND", "MCP 服务不存在")
            n = CM.delete_server(conn, server_id)
        finally:
            conn.close()
        return ok({"deleted": n})

    @api.post("/creative/mcp/discover")
    async def creative_mcp_discover(req: Request):
        """探活 + 拉工具清单（tools/list）。默认不落库；传 server_id 则写回状态与工具缓存。

        body: {transport, endpoint?, command?, args?, env?, auth?, server_id?}
        失败（连接/握手/超时）→ MCP_OFFLINE，禁止静默吞（CLOSE-02）。
        """
        b = await req.json()
        server_id = (b.get("server_id") or "").strip()
        try:
            res = await CM.discover_server_async(b)
        except MCPOfflineError as e:
            raise ApiError("MCP_OFFLINE", "MCP 服务不可达：%s" % e)
        except ValueError as e:
            raise ApiError("MCP_REGISTER_INVALID", "探活参数不完整或非法：%s" % e)
        if server_id:
            conn = get_conn()
            try:
                CM.set_server_status(conn, server_id, res["status"], res["tools"])
            finally:
                conn.close()
        return ok(res)

    @api.put("/creative/roles/{role_id}/mcp")
    async def creative_roles_set_mcp(role_id: str, req: Request):
        """更新角色绑定的 MCP 服务列表。body: {mcp: [server_id, ...]}"""
        b = await req.json()
        mcp_ids = b.get("mcp") or []
        if not isinstance(mcp_ids, list):
            mcp_ids = [mcp_ids]
        conn = get_conn()
        try:
            ok_valid, missing = CM.validate_mcp_ids(conn, mcp_ids)
            if not ok_valid:
                raise ApiError("MCP_ID_INVALID", "引用的 MCP 服务不存在：" + ",".join(missing))
            role = CR.update_role(conn, role_id, {"mcp": mcp_ids})
            if not role:
                raise ApiError("ROLE_NOT_FOUND", "角色不存在")
        finally:
            conn.close()
        return ok({"role": role})

    # ==================================================================
    # 记忆与上下文工程（2026-09-10）：核心永久记忆 / 笔记 / 压缩 / 召回 / 仪表
    # 逻辑在 server/creative/memory.py，本文件只挂端点（遵守门面红线）
    # ==================================================================
    @api.get("/creative/memory/core")
    async def creative_memory_core_list(scope: str = "global"):
        """列出核心永久记忆块（跨会话常驻）。"""
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            return ok({"items": CMEM.list_core_blocks(conn, scope)})
        finally:
            conn.close()

    @api.post("/creative/memory/core")
    async def creative_memory_core_upsert(req: Request):
        """新增/更新核心记忆块（幂等：同 block_id 覆盖）。

        body: { block_id, title?, content?, scope?, pinned?, source? }
        """
        b = await req.json()
        block_id = (b.get("block_id") or "").strip()
        if not block_id:
            raise ApiError("MEMORY_ID_INVALID", "block_id 必填")
        content = (b.get("content") or "").strip()
        if not content and not b.get("title"):
            raise ApiError("MEMORY_EMPTY", "记忆内容不能为空")
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            block = CMEM.upsert_core_block(
                conn, block_id, title=b.get("title"), content=content,
                scope=(b.get("scope") or "global").strip() or "global",
                pinned=b.get("pinned"), source=b.get("source"),
                updated_by=(b.get("updated_by") or "user").strip() or "user")
            return ok({"block": block})
        except ValueError as e:
            raise ApiError("MEMORY_ID_INVALID", str(e))
        except Exception as e:
            logger.exception("[memory] core upsert failed")
            raise ApiError("MEMORY_SAVE_FAILED", "核心记忆写入失败：%s" % str(e)[:200])
        finally:
            conn.close()

    @api.delete("/creative/memory/core/{block_id}")
    async def creative_memory_core_delete(block_id: str):
        """删除核心记忆块（幂等：不存在也返回成功）。"""
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            deleted = CMEM.delete_core_block(conn, block_id)
            return ok({"block_id": block_id, "deleted": deleted})
        finally:
            conn.close()

    @api.get("/creative/session/{session_id}/notes")
    async def creative_session_notes_list(session_id: str, pinned_only: int = 0):
        """会话笔记列表（pinned_only=1 只取常驻笔记）。"""
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            return ok({"items": CMEM.list_notes(conn, session_id,
                                                pinned_only=bool(pinned_only))})
        finally:
            conn.close()

    @api.post("/creative/session/{session_id}/notes")
    async def creative_session_notes_add(session_id: str, req: Request):
        """新增会话笔记。body: { content, round_no?, record_id?, pinned? }"""
        b = await req.json()
        content = (b.get("content") or "").strip()
        if not content:
            raise ApiError("NOTE_EMPTY", "笔记内容不能为空")
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            nid = CMEM.add_note(conn, session_id, content,
                                round_no=int(b.get("round_no") or 0),
                                record_id=(b.get("record_id") or "").strip(),
                                pinned=1 if b.get("pinned") else 0)
            return ok({"note_id": nid})
        except ValueError as e:
            raise ApiError("NOTE_EMPTY", str(e))
        except Exception as e:
            logger.exception("[memory] note add failed")
            raise ApiError("MEMORY_SAVE_FAILED", "笔记保存失败：%s" % str(e)[:200])
        finally:
            conn.close()

    @api.delete("/creative/session/{session_id}/notes/{note_id}")
    async def creative_session_notes_delete(session_id: str, note_id: str):
        """删除笔记（幂等）。"""
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            deleted = CMEM.delete_note(conn, note_id)
            return ok({"note_id": note_id, "deleted": deleted})
        finally:
            conn.close()

    @api.put("/creative/session/{session_id}/notes/{note_id}")
    async def creative_session_notes_update(session_id: str, note_id: str, req: Request):
        """更新笔记（置顶 / 改内容）。body: { content?, pinned? }"""
        b = await req.json()
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            # 置顶切换：校验归属（防越权改他人会话的笔记）
            row = conn.execute(
                "SELECT note_id FROM creative_session_notes WHERE note_id=? AND session_id=?",
                (note_id, session_id)).fetchone()
            if not row:
                raise ApiError("NOTE_NOT_FOUND", "笔记不存在")
            updated = CMEM.update_note(
                conn, note_id,
                content=(b.get("content") if "content" in b else None),
                pinned=(1 if b.get("pinned") else 0) if "pinned" in b else None)
            return ok({"note_id": note_id, "updated": updated})
        except ApiError:
            raise
        except Exception as e:
            logger.exception("[memory] note update failed")
            raise ApiError("MEMORY_SAVE_FAILED", "笔记更新失败：%s" % str(e)[:200])
        finally:
            conn.close()

    @api.get("/creative/session/{session_id}/recall")
    async def creative_session_recall(session_id: str, q: str = "", top_k: int = 5):
        """历史召回：按关键词从本会话历史记录检索片段（FTS5，降级 LIKE）。"""
        if not (q or "").strip():
            raise ApiError("BAD_PARAMS", "缺少检索词 q")
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            return ok({"items": CMEM.recall(conn, session_id, q, top_k=top_k)})
        finally:
            conn.close()

    @api.post("/creative/session/{session_id}/compact")
    async def creative_session_compact(session_id: str, req: Request):
        """手动触发上下文压缩（补偿入口，REDUN-05）。

        body: { force?: 1|0, model?: str }
        force=1 时即使未超预算也压缩（用于用户手动整理）。
        """
        b = await req.json()
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            srow = SESS.get_session_row(conn, session_id)
            if not srow:
                raise ApiError("NOT_FOUND", "会话不存在")
            msgs = SESS.get_agent_ctx(conn, session_id) or []
            if not msgs:
                raise ApiError("BAD_PARAMS", "该会话暂无可压缩的上下文")
            budget = 0 if b.get("force") else CMEM.DEFAULT_MAX_CTX
            kept, info = CMEM.maybe_compact(
                conn, session_id, msgs, int(srow.get("round_no") or 0),
                model=(b.get("model") or "").strip() or None,
                max_context_tokens=budget)
            SESS.save_agent_ctx(conn, session_id, kept,
                                round_no=int(srow.get("round_no") or 0))
            return ok({"session_id": session_id, **info,
                       "kept": len(kept),
                       "stats": CMEM.context_stats(conn, session_id, kept)})
        except ApiError:
            raise
        except Exception as e:
            logger.exception("[memory] compact endpoint failed")
            raise ApiError("COMPACT_FAILED", "上下文压缩失败：%s" % str(e)[:200])
        finally:
            conn.close()

    @api.get("/creative/session/{session_id}/context")
    async def creative_session_context(session_id: str):
        """上下文仪表：消息条数 / 估算 token / 压缩次数 / 摘要长度 / 笔记数。"""
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            msgs = SESS.get_agent_ctx(conn, session_id) or []
            return ok({"stats": CMEM.context_stats(conn, session_id, msgs)})
        finally:
            conn.close()

    @api.post("/creative/session/{session_id}/summary")
    async def creative_session_summary_set(session_id: str, req: Request):
        """手动编辑本会话滚动摘要（记忆面板「本会话」Tab 用）。body: { summary }"""
        b = await req.json()
        text = (b.get("summary") or "").strip()
        if not text:
            raise ApiError("MEMORY_EMPTY", "摘要内容不能为空")
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            srow = SESS.get_session_row(conn, session_id)
            if not srow:
                raise ApiError("NOT_FOUND", "会话不存在")
            CMEM._set_summary(conn, session_id, text[:6000])
            return ok({"summary": text[:6000],
                       "until_round": int(srow.get("ctx_summary_until_round") or 0)})
        except ApiError:
            raise
        except Exception as e:
            logger.exception("[memory] summary set failed")
            raise ApiError("MEMORY_SAVE_FAILED", "摘要保存失败：%s" % str(e)[:200])
        finally:
            conn.close()

    @api.get("/creative/sessions/search")
    async def creative_session_search(q: str = "", limit: int = 30):
        """会话库全文搜索（M5）：标题 LIKE + 召回索引子串命中。

        返回结构化列表（与 /creative/session/list 同构），每条带 match 片段。
        """
        if not (q or "").strip():
            raise ApiError("BAD_PARAMS", "缺少搜索词 q")
        conn = get_conn()
        try:
            CMEM.ensure_memory_tables(conn)
            like = "%" + (q or "").strip()[:40] + "%"
            rows = conn.execute(
                "SELECT session_id, title, status, updated_at, mode FROM creative_sessions "
                "WHERE title LIKE ? ORDER BY updated_at DESC LIMIT ?",
                (like, int(limit or 30))).fetchall()
            items = []
            for r in rows:
                d = dict(r)
                items.append({"session_id": d["session_id"], "title": d["title"],
                              "status": d.get("status") or "草稿",
                              "mode": d.get("mode") or "", "updated_at": d.get("updated_at") or 0,
                              "match": "title"})
            # 召回索引补充命中（历史内容包含关键词的会话）
            try:
                seen = {it["session_id"] for it in items}
                hits = conn.execute(
                    "SELECT DISTINCT session_id, snippet(creative_recall_fts, 4, '【', '】', '…', 12) AS sn "
                    "FROM creative_recall_fts WHERE content LIKE ? LIMIT ?",
                    (like, int(limit or 30))).fetchall()
                for h in hits:
                    hd = dict(h)
                    if hd["session_id"] in seen:
                        continue
                    seen.add(hd["session_id"])
                    # 用 session_id 反查标题（避免再查，O(1) 内存可接受）
                    row = conn.execute(
                        "SELECT title, status, updated_at, mode FROM creative_sessions "
                        "WHERE session_id=?", (hd["session_id"],)).fetchone()
                    if not row:
                        continue
                    rd = dict(row)
                    items.append({"session_id": hd["session_id"], "title": rd.get("title") or "未命名",
                                  "status": rd.get("status") or "草稿", "mode": rd.get("mode") or "",
                                  "updated_at": rd.get("updated_at") or 0,
                                  "match": "content", "snippet": hd.get("sn") or ""})
            except Exception as e:
                logger.warning("[memory] session search recall failed: %s", e)
            return ok({"items": items})
        finally:
            conn.close()
