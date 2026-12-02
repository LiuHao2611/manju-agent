# -*- coding: utf-8 -*-
"""Lock 锁定阶段（P1 M2 · 标准肖像 + 参考图集）。

一键为角色生成：标准肖像（正面中性表情）+ 4 张参考图
（front / three_quarter / expression / full_body），光线一致；
每张生成后提取 512 维身份向量落库，供后续 Lock-Then-Animate 一致性注入。

实现要点：
- 复用现有 ComfyUI 文生图（ai_local._comfy_text2img）与 insightface 向量提取
  （features.extract_face_vector）；不手搓节点（铁律 1.2）。
- 所有外部依赖（ComfyUI / insightface）缺失时**诚实抛错**，绝不静默降级成
  「无锁脸」空图（P1 红线的核心要求之一）。
- 图像落 server/outputs/references/，经 /file?name= 服务（与角色卡一致）。
"""
import os
import time
import re
import json
import base64
import uuid
import logging
import hashlib

from db import get_conn

logger = logging.getLogger("reference_set")

# ---------------------------------------------------------------------------
# 参考图类型（2026-09-17 重构：一次性并行 5 张 → 串行图生图链式）
#
#   standard_portrait  基础设定图（文生图，含角色全部设定：年龄/性别/五官/服装/发型/体型）
#        ↓ 图生图（作为参考图）
#   styling            定妆照（正面站姿，脸与基础图 100% 一致）
#        ↓ 图生图（作为参考图）
#   front_half         四视图 · 正面半身
#   front_full         四视图 · 正面全身
#   side_full          四视图 · 侧面全身
#   back_full          四视图 · 背面全身   （四视图背景统一纯白）
#        ↓ 本地 Pillow 拼接（不调用模型）
#   overview           16:9 设定总览图
#
# 旧版「一次性并行 4 张」（front/three_quarter/expression/full_body）不再生成，
# 存量数据保留可查、可单独重生成，故仍留在 REF_KINDS 白名单内（写入前校验用）。
# ---------------------------------------------------------------------------
CHAIN_KINDS = ["standard_portrait", "styling", "front_half", "front_full", "side_full", "back_full"]
# 四视图（定妆照 → 图生图）
VIEW_KINDS = ["front_half", "front_full", "side_full", "back_full"]
# 本地拼接总览图（非模型产物）
OVERVIEW_KIND = "overview"
# 旧版一次性并行 4 张（存量兼容）
LEGACY_KINDS = ["front", "three_quarter", "expression", "full_body"]
# 写入白名单：DB 已解除 CHECK 枚举，合法性在此校验（REDUN-03 输入先校验）
REF_KINDS = CHAIN_KINDS + [OVERVIEW_KIND] + LEGACY_KINDS
# 兼容旧调用方语义：参考图集 = 四视图
SET_KINDS = VIEW_KINDS
# 需要「参考图输入」的类型（图生图阶段，缺 init_image 必须诚实报错）
I2I_KINDS = ["styling"] + VIEW_KINDS
# 供前端/日志展示的中文名
REF_KIND_LABELS = {
    "standard_portrait": "基础设定图",
    "styling": "定妆照",
    "front_half": "正面半身",
    "front_full": "正面全身",
    "side_full": "侧面全身",
    "back_full": "背面全身",
    "overview": "设定总览图",
    "front": "正面（旧）",
    "three_quarter": "四分之三侧（旧）",
    "expression": "表情（旧）",
    "full_body": "全身（旧）",
}
# 道具/场景专属标签（2026-09-18：道具没有"定妆照/正面半身"概念，按类型分标签）
REF_KIND_LABELS_PROP = {
    "standard_portrait": "正面主图",
    "styling": "3/4 视角",
    "front_half": "正面细节",
    "front_full": "正面全貌",
    "side_full": "侧面",
    "back_full": "背面",
    "overview": "设定总览图",
}
REF_KIND_LABELS_SCENE = {
    "standard_portrait": "基础全景",
    "styling": "中全景",
    "front_half": "中景·重点",
    "front_full": "全景全貌",
    "side_full": "侧面机位",
    "back_full": "背面机位",
    "overview": "设定总览图",
}


def ref_kind_label(asset_type, ref_kind):
    """按资产类型返回该段中文名（role=角色标签 / prop=道具标签 / scene=场景标签）。"""
    t = (asset_type or "").lower()
    if t == "prop":
        return REF_KIND_LABELS_PROP.get(ref_kind, ref_kind)
    if t == "scene":
        return REF_KIND_LABELS_SCENE.get(ref_kind, ref_kind)
    return REF_KIND_LABELS.get(ref_kind, ref_kind)

# 生成输出目录（server/outputs/references，D 盘，无创性写盘）
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUTS = os.path.join(_BASE, "outputs")
REF_OUT = os.path.join(OUTPUTS, "references")

# 无风格锚点时的中性兜底（仅兜底用，主键来自 P0 M5 风格锚点，绝不写死）。
_LIGHTING_DEFAULT = "neutral balanced lighting, soft even illumination, consistent lighting, high detail"
# 风格锚点 lighting token → 自然语言光线描述（与 P0 M5 _decide_style_spec 取值对齐）。
_LIGHTING_MAP = {
    "warm_cinematic": "warm cinematic lighting, golden hour tone, soft key light",
    "cool_cinematic": "cool cinematic lighting, blue hour tone, cool fill light",
    "neutral_balanced": "neutral balanced lighting, soft even illumination",
    # 中文别名（风格锚点允许中文值，2026-09-18：避免输出"硬光 lighting"中英混排）
    "硬光": "hard lighting, high contrast, crisp shadow edges",
    "柔光": "soft lighting, gentle diffusion, low contrast shadow",
    "冷光": "cool lighting, blue-leaning tone, cool fill",
    "暖光": "warm lighting, amber tone, golden cast",
    "自然光": "natural light, realistic daylight, soft ambient",
    "晨光": "soft morning light, low angle golden shaft",
    "逆光": "backlight, rim light, silhouette edge glow",
    "高对比": "high contrast lighting",
    "低对比": "low contrast lighting",
    "平光": "even flat lighting, no harsh shadow",
}


def get_style_anchor_for_asset(asset_id):
    """按 asset → project 解析 P0 M5 全局风格锚点（光线/色调/情绪）。

    输入：asset_id → 处理：查 assets.project_id → db.get_project_style_anchor → 输出：
    style_anchor dict（含 lighting/color_temperature/mood/reference_image）或空 dict
    （项目尚未生成风格锚点时）。缺失即空（由调用方中性兜底），绝不抛错。
    """
    try:
        import db
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT project_id FROM assets WHERE asset_id=?", (asset_id,)
            ).fetchone()
            pid = row["project_id"] if row else None
        finally:
            conn.close()
        if pid:
            return db.get_project_style_anchor(pid) or {}
    except Exception:
        pass
    return {}


def _lighting_phrase(anchor):
    """从风格锚点推导光线描述（与 P0 M5 同一来源，杜绝写死）。

    输出：(phrase, src)。src 用于日志证明光线来自风格锚点而非硬编码。
    """
    if not anchor:
        return _LIGHTING_DEFAULT, "fallback_neutral"
    lighting = anchor.get("lighting") or "neutral_balanced"
    phrase = _LIGHTING_MAP.get(lighting)
    if phrase is None:
        # 中文/未知光线值：不再拼"xx lighting"中英混排（本地模型不识别），回中性兜底
        if any(ord(c) > 127 for c in lighting):
            return _LIGHTING_DEFAULT, lighting
        phrase = lighting.replace("_", " ") + " lighting"
    return phrase, lighting


# 各类型的构图/表情指令（与一致句叠加，逐字锁定角色外观）
# 图生图阶段（定妆照 / 四视图）统一身份锁前缀（2026-09-17 新增）。
# 方法论来源：CSDN《AI角色设计保姆级教程：从一张脸到完整人物设定》(2026-09-05, CC 4.0 BY-SA)
#   「修改时必须写明两部分：要改什么 + 不能改什么，重点在后者」。
# 每次图生图都要显式写死「不能改的脸/发型/身材」，否则模型会重新脑补一张脸。
_I2I_IDENTITY_LOCK = (
    "based on the given reference image, generate the SAME person, "
    "keeping face shape, facial features, hairstyle, hair color, body proportions and outfit "
    "100% identical to the reference image, "
)
# 纯白背景 + 平光（四视图统一，便于下游扣图 / 当参考图再喂模型）
_PLAIN_WHITE = "plain pure white background, no scene elements, even flat soft lighting, no harsh shadow"

_KIND_PROMPTS = {
    # ---- 链式：基础设定图（文生图，含角色全部设定）----
    "standard_portrait": (
        "a full character design reference sheet, single character, front facing, "
        "neutral calm expression, half-body portrait, looking at camera, "
        "complete costume and hairstyle clearly visible, plain clean background, "
        "uniform soft lighting, high detail"
    ),
    # ---- 链式：定妆照（图生图，输入=基础设定图）----
    "styling": (
        _I2I_IDENTITY_LOCK
        + "front facing standing pose, costume styling details fully visible, "
        + _PLAIN_WHITE
    ),
    # ---- 链式：四视图（图生图，输入=定妆照；仅观察角度变化）----
    "front_half": (
        _I2I_IDENTITY_LOCK
        + "front view half-body framing, only the camera framing changes, " + _PLAIN_WHITE
    ),
    "front_full": (
        _I2I_IDENTITY_LOCK
        + "front view full body shot, standing, head to toe fully visible, "
        "only the camera angle changes, " + _PLAIN_WHITE
    ),
    "side_full": (
        _I2I_IDENTITY_LOCK
        + "side profile view full body shot, standing, head to toe fully visible, "
        "only the observation angle changes, " + _PLAIN_WHITE
    ),
    "back_full": (
        _I2I_IDENTITY_LOCK
        + "back view full body shot, seen from behind, head to toe fully visible, "
        "only the observation angle changes, " + _PLAIN_WHITE
    ),
    # ---- 旧版一次性并行 4 张（存量兼容，不再生成）----
    "front": "front facing, calm expression, half-body portrait, looking at camera",
    "three_quarter": "three quarter view, slight head turn, half-body portrait",
    "expression": "front facing, gentle smile, vivid expression, half-body portrait",
    "full_body": "full body shot, standing, entire figure visible, front facing",
}
# 负面提示词（统一英文化，2026-09-18：所有资产卡一律带上，防止文字/水印/乱码/畸形）
_NEGATIVE_PROMPT_EN = (
    "lowres, blurry, distorted, deformed, bad anatomy, bad proportions, "
    "extra fingers, extra limbs, fused fingers, missing fingers, mutated hands, "
    "merged objects, duplicate, duplicated features, watermark, text, logo, "
    "signature, caption, jpeg artifacts, oversaturated, overexposed, underexposed, "
    "low contrast, color noise, chromatic aberration, cut off, frame, border, "
    "ugly, poor quality, messy background, out of focus, "
    "broken face, deformed face, asymmetric eyes, cross-eyed, extra eyes, "
    "halo, color bleeding, disconnected background, uneven lighting, flat lighting"
)

# 风格/质感统一词（Seedream 5.0 Pro 官方公式 Style 槽：用镜头/质感/分辨率具体词替代"电影感"模糊词，
# 2026-09-24 全网示例整合。角色=人像摄影质感、场景=电影宽画幅质感、道具=棚拍产品质感）
_STYLE_PHRASE_ROLE = (
    "cinematic photorealistic portrait, ultra detailed skin texture, "
    "shallow depth of field, 85mm lens look, high resolution"
)
_STYLE_PHRASE_SCENE = (
    "cinematic wide shot, photorealistic, ultra detailed, "
    "natural perspective, high resolution"
)
_STYLE_PHRASE_PROP = (
    "studio product photography, photorealistic, ultra detailed material texture, "
    "soft shadow, high resolution"
)

# 场景/道具的参考图模板：强制「无人物」避免文生图模型把道具/场景脑补出人物
# （背景：此前 scene/prop 与 role 共用 _KIND_PROMPTS，导致场景图/道具图出现人物形象）
_KIND_PROMPTS_SCENE = {
    # ---- 链式：基础全景（文生图，景别=大全景 establishing，从门口往里看）----
    "standard_portrait": (
        "wide establishing shot from the main entrance doorway looking into the location, "
        "cinematic composition, no people, no characters, no humans, scene fills the frame, "
        "clear spatial depth, key landmarks and layout visible"
    ),
    # ---- 链式：同一场景图生图，机位/景别显式变化（输入=基础全景）----
    # 修 2026-09-18：去掉 keep exact layout（与机位变化矛盾，模型复制基础图导致各段构图雷同）；
    # 改为 keep same objects/lighting + 显式相机位置/角度指令。
    "styling": (
        "based on the given reference image, keep the same location, same objects, props and lighting, "
        "but move the camera to the opposite end of the room looking back toward the entrance, "
        "medium wide shot, no people, no characters, no humans"
    ),
    "front_half": (
        "based on the given reference image, keep the same location, same objects, props and lighting, "
        "but place the camera near the main windows/wall of interest, at eye level, "
        "medium shot emphasizing that wall and key elements, no people, no characters, no humans"
    ),
    "front_full": (
        "based on the given reference image, keep the same location, same objects, props and lighting, "
        "but raise the camera to a high overhead angle looking down, "
        "full wide high-angle view showing the entire floor plan and all landmarks, no people, no characters, no humans"
    ),
    "side_full": (
        "based on the given reference image, keep the same location, same objects, props and lighting, "
        "but rotate the camera 90 degrees to a side angle, looking across the space from one lateral wall to the other, "
        "wide side-view composition, no people, no characters, no humans"
    ),
    "back_full": (
        "based on the given reference image, keep the same location, same objects, props and lighting, "
        "but move the camera to the back wall looking back at the entrance doorway, "
        "reverse-angle wide shot, no people, no characters, no humans"
    ),
    # ---- 旧版一次性并行 4 张（存量兼容，不再生成）----
    "front": "wide shot from low angle, empty environment, no people, no characters, no humans",
    "three_quarter": "wide shot from side angle, empty environment, no people, no characters, no humans",
    "expression": "medium shot of empty environment with lighting detail, no people, no characters, no humans",
    "full_body": "full panoramic shot of the whole space, empty, no people, no characters, no humans",
}
_KIND_PROMPTS_PROP = {
    # ---- 链式：正面主图（文生图，主体居中完整可见）----
    "standard_portrait": (
        "hero product shot, the object centered and fully visible, "
        "isolated subject, no people, no characters, no humans, clean composition"
    ),
    # ---- 链式：同一道具图生图，多角度递进（输入=上一段产物）----
    "styling": (
        "based on the given reference image, keep the exact same object, material, color and texture, "
        "three-quarter angle hero shot, isolated subject, no people, no characters, no humans"
    ),
    "front_half": (
        "based on the given reference image, keep the exact same object, material, color and texture, "
        "front close-up detail shot, texture and details clearly visible, isolated subject, no people"
    ),
    "front_full": (
        "based on the given reference image, keep the exact same object, material, color and texture, "
        "full front view of the complete object, isolated subject, no people, no characters, no humans"
    ),
    "side_full": (
        "based on the given reference image, keep the exact same object, material, color and texture, "
        "side profile view of the complete object, isolated subject, no people, no characters, no humans"
    ),
    "back_full": (
        "based on the given reference image, keep the exact same object, material, color and texture, "
        "back view of the complete object, isolated subject, no people, no characters, no humans"
    ),
    # ---- 旧版一次性并行 4 张（存量兼容，不再生成）----
    "front": "front close-up of the object, isolated, no people, no characters, no humans",
    "three_quarter": "three quarter angle close-up of the object, isolated, no people, no characters, no humans",
    "expression": "detail macro close-up of the object, isolated, no people, no characters, no humans",
    "full_body": "full view of the object in scene context but object is the focus, no people, no characters, no humans",
}


# ---------------------------------------------------------------------------
# 提示词英文化（2026-09-18 用户红线）：中文字段 → 英文。
# 联网翻译（MyMemory 免费端点，无 key）+ 常见词确定性兜底 + 内存/DB 双缓存；
# 失败降级返回原文并告警（绝不阻断生成）。中文原文经 preview.zh 供前端阅读。
# ---------------------------------------------------------------------------
_TRANS_CACHE = {}
_ZH_EN_FALLBACK = {
    "硬光": "hard lighting", "柔光": "soft lighting", "冷光": "cool lighting",
    "暖光": "warm lighting", "自然光": "natural light", "晨光": "morning light",
    "夕阳": "sunset light", "逆光": "backlight", "侧光": "side light",
    "高对比": "high contrast", "低对比": "low contrast", "浅景深": "shallow depth of field",
    "大景深": "deep depth of field", "写实": "photorealistic", "电影感": "cinematic",
    "高清": "high detail", "特写": "close-up", "中景": "medium shot",
    "全景": "wide shot", "背景虚化": "blurred background", "虚化": "bokeh",
    "校服": "school uniform", "短发": "short hair", "长发": "long hair",
    "马尾": "ponytail", "刘海": "bangs", "男生": "boy", "女生": "girl",
    "男学生": "male student", "女学生": "female student", "少年": "teenage boy",
    "少女": "teenage girl", "高中生": "high school student", "中学生": "middle school student",
    "小学生": "primary school student", "皮肤": "skin", "肤色": "skin tone",
    "眼睛": "eyes", "鼻梁": "nose bridge", "嘴唇": "lips", "眉毛": "eyebrows",
    "体型": "body shape", "身高": "height", "偏瘦": "slim", "清瘦": "slender",
    "高个": "tall", "中等身高": "medium height", "服装": "outfit", "衣服": "clothes",
}

def _zh_en_fallback(text):
    out = text
    for zh, en in _ZH_EN_FALLBACK.items():
        out = out.replace(zh, en)
    return out

def _net_translate(text, timeout=6, langpair="zh-CN|en"):
    """联网翻译（MyMemory 免费端点，无需 key）。失败返回 None（调用方降级）。"""
    import urllib.parse, urllib.request
    try:
        q = urllib.parse.quote(text)
        url = "https://api.mymemory.translated.net/get?q=%s&langpair=%s" % (q, langpair)
        req = urllib.request.Request(url, headers={"User-Agent": "manju-agent/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        # MyMemory 错误：responseStatus 非 200，或 translatedText 本身就是错误说明
        # （如 "QUERY LENGTH LIMIT EXCEEDED. MAX ALLOWED QUERY : 500 CHARS"）——必须识别，
        # 否则错误串会被当译文写进提示词（2026-09-19 线上事故）。
        status = (data or {}).get("responseStatus")
        if status not in (200, "200", None):
            return None
        t = ((data or {}).get("responseData") or {}).get("translatedText")
        BAD = ("MYMEMORY WARNING", "QUERY LENGTH", "LIMIT EXCEEDED",
               "QUERY NOT SPECIFIED", "INVALID TARGET LANG")
        if t and t.strip() and not any(b in t.upper() for b in BAD):
            return t.strip()
    except Exception:
        pass
    return None

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _has_cjk(text):
    """是否含中文字符（\u4e00-\u9fff）。用于判断提取的 prompt 是否已英文。"""
    return bool(text) and bool(_CJK_RE.search(text))


_LATIN_RE = re.compile(r"[a-zA-Z]")


def _maybe_translate_en(text):
    """有中文才翻译，已英文原样返回（2026-09-18：提取阶段 prompt 直接产英文后，
    跳过机翻避免二次损耗；存量中文 prompt 仍走翻译回退）。
    修 2026-09-18：英文为主、只混少量中文片段（招牌/木牌/欠条上的字）时，
    保留中文原文不整体翻译——否则 MyMemory 会把「半日闲」翻成拼音 Ban Ri Xian。"""
    if not text:
        return text
    if not _has_cjk(text):
        return text
    cjk = len(_CJK_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    if latin >= 30 and cjk < latin * 0.3:
        return text  # 主体已是英文，中文片段=画面文字内容，保留
    return _translate_en(text)


_LEAD_CN = re.compile(r"^(?:静态画面|静态图片|画面描述|图片描述|静态场景)[：:，,、\s]*", re.I)
_LEAD_EN = re.compile(r"^(?:static\s+(?:images?|picture|scene|shot)|image\s+description)[：:，,、\s]*", re.I)


def _clean_prompt_lead(text):
    """剥掉提取 prompt 开头的叙事性前缀（中文「静态画面：」/ 机翻直译
    「Static images:」等）——这些对生图模型是噪声词，不是画面要素。"""
    if not text:
        return text
    t = _LEAD_CN.sub("", text.strip())
    t = _LEAD_EN.sub("", t)
    return t.strip()


def _translate_en(text):
    """中文字段 → 英文（联网翻译 + 缓存 + 确定性兜底）。失败降级返回原文并告警。"""
    if not text or not text.strip():
        return text or ""
    key = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
    cached = _TRANS_CACHE.get(key)
    if cached is not None:
        return cached
    # DB 持久化缓存（settings 表 key=translate:v1:{hash}）
    try:
        conn = get_conn()
        row = conn.execute("SELECT value FROM settings WHERE key=?", ("translate:v1:" + key,)).fetchone()
        conn.close()
        if row and row["value"]:
            _TRANS_CACHE[key] = row["value"]
            return row["value"]
    except Exception:
        pass
    t = _net_translate(text)
    if not t or t == text:
        t = _zh_en_fallback(text)
        if t == text:
            logger.warning("[REF-TRANSLATE] 翻译失败，提示词保留中文原文（模型可能不识别）: %.40s", text)
            _TRANS_CACHE[key] = text
            return text
    _TRANS_CACHE[key] = t
    try:
        conn = get_conn()
        conn.execute("INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?,?,strftime('%s','now'))",
                    ("translate:v1:" + key, t))
        conn.commit()
        conn.close()
    except Exception:
        pass
    return t

def _dims_for(asset_type, ref_kind, engine):
    """尺寸按资产类型与段位：场景基础图 16:9 横构图；角色保持竖版；道具方图。"""
    if ref_kind == "standard_portrait":
        if asset_type == "scene":
            return (1280, 720) if engine == "local" else (1344, 768)
        if asset_type == "prop":
            return (1024, 1024)
        return (768, 1024)
    if ref_kind == "front_half":
        if asset_type == "role":
            return (896, 1152) if engine == "online" else (1024, 1024)
        return (1024, 1024)
    if ref_kind in ("front_full", "side_full", "back_full"):
        if asset_type == "role":
            return (832, 1248) if engine == "online" else (1024, 1024)
        return (1024, 1024)
    return (1024, 1024)

def _persist_reference_image(asset_id, ref_kind, local_path):
    """把生成图落到 outputs/references/ref-<asset_id>-<kind>.png，返回可服务 URL。"""
    os.makedirs(REF_OUT, exist_ok=True)
    fname = "ref-%s-%s.png" % (asset_id, ref_kind)
    dest = os.path.join(REF_OUT, fname)
    if os.path.abspath(local_path) != os.path.abspath(dest):
        import shutil
        shutil.copyfile(local_path, dest)
    return "/file?name=" + fname


def _encode_vector(vec):
    """把 numpy 512 维向量编码为 base64 文本（与 asset_stages 一致）。"""
    import numpy as np
    return base64.b64encode(np.asarray(vec, dtype="float32").reshape(-1).tobytes()).decode("ascii")


def _store_reference_retry(asset_id, ref_kind, image_url, face_vector_b64):
    """落库幂等 upsert + SQLite 写锁冲突重试（并发一键生成多任务时 database is locked，
    CLOSE-05 退避 1s/2s/4s ≤3 次；仍失败如实上浮，不静默吞）。"""
    import time as _t
    last = None
    for _i in range(3):
        conn = get_conn()
        try:
            rid = _store_reference(conn, asset_id, ref_kind, image_url, face_vector_b64)
            conn.commit()
            return rid
        except Exception as _e:
            last = _e
            try:
                conn.rollback()
            except Exception:
                pass
            if _i < 2:
                _t.sleep(1 * (2 ** _i))
        finally:
            try:
                conn.close()
            except Exception:
                pass
    raise last


def _store_reference(conn, asset_id, ref_kind, image_url, face_vector_b64):
    """upsert 一条参考图集记录（按 asset_id + ref_kind 幂等）。

    DB 已解除 ref_kind 枚举 CHECK（db._migrate_asset_reference_set_free_kind），
    合法性在此校验（REDUN-03 输入先 schema 校验），未知类型诚实抛错而非写脏数据。
    """
    if ref_kind not in REF_KINDS:
        raise ValueError(
            "未知参考图类型: %s（可选：%s）" % (ref_kind, ", ".join(REF_KINDS))
        )
    existing = conn.execute(
        "SELECT ref_id FROM asset_reference_set WHERE asset_id=? AND ref_kind=?",
        (asset_id, ref_kind),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE asset_reference_set SET image_url=?, face_vector=?, created_at=strftime('now') WHERE ref_id=?",
            (image_url, face_vector_b64, existing["ref_id"]),
        )
        ref_id = existing["ref_id"]
    else:
        ref_id = "REF-" + uuid.uuid4().hex[:20]
        conn.execute(
            "INSERT INTO asset_reference_set (ref_id, asset_id, ref_kind, image_url, face_vector, created_at) "
            "VALUES (?,?,?,?,?,strftime('now'))",
            (ref_id, asset_id, ref_kind, image_url, face_vector_b64),
        )
    # 标准肖像：同步进独立 standard_portrait 表（手册 §4，主存储）；
    # asset_reference_set 仍保留该行作参考图集展示（非侵入）。
    if ref_kind == "standard_portrait":
        conn.execute(
            "INSERT INTO standard_portrait (asset_id, image_path, created_at) VALUES (?,?,strftime('now')) "
            "ON CONFLICT(asset_id) DO UPDATE SET image_path=excluded.image_path, created_at=excluded.created_at",
            (asset_id, image_url),
        )
        # 封面联动：标准肖像即角色卡缩略图（前端取 assets.cover_url），
        # 否则生成成功后卡片缩略图永远不变（用户可见缺陷）。
        conn.execute(
            "UPDATE assets SET cover_url=?, updated_at=strftime('%s','now') WHERE asset_id=?",
            (image_url, asset_id),
        )
    return ref_id


def _build_prompt(asset_id, ref_kind, anchor=None):
    """按资产类型拼装该类型的生成提示词（光线来自风格锚点）。

    输入：asset_id + ref_kind + style_anchor(可选，缺则现取) → 处理：拼装 →
    输出：自然语言提示词（光线一致词统一来自 P0 M5 风格锚点）。

    类型分支（关键修复）：
      - role：身份卡 outfit/hairstyle/body_type + "single character portrait" + 一致性
      - scene：P1 提取的 assets.prompt（环境描述）+ consistency_sentence + "no people"
      - prop：P1 提取的 assets.prompt（物品描述）+ consistency_sentence + "no people"
    修复前所有类型共用角色模板，场景图/道具图被画成人物肖像。
    """
    import features
    conn = get_conn()
    try:
        # 之前 P1 提示词虽然给了 stage_hint，但 assets 表 schema 没这列、
        # 也没在提取时 INSERT；改用 description 启发式推年龄，不依赖不存在的列
        # （错误教训：no such column: stage_hint 必现于重启后第一次生图）
        arow = conn.execute(
            "SELECT type, name, description, prompt, consistency_sentence, project_id "
            "FROM assets WHERE asset_id=?", (asset_id,)
        ).fetchone()
        card = features.get_identity_card(conn, asset_id) or {}
    finally:
        conn.close()
    if not arow:
        return ""
    asset_type = (arow["type"] or "").strip().lower()
    name = arow["name"] or "该资产"
    asset_prompt = (arow["prompt"] or "").strip()
    asset_cs = (arow["consistency_sentence"] or "").strip()
    asset_desc = (arow["description"] or "").strip()

    if asset_type == "role":
        # 角色 prompt 必须显式锁定年龄/性别/关键外貌，否则模型会脑补漂移
        # （之前 "single character portrait of 程晴, 蓝白校服, 单马尾, 娇小" 没指定年龄，
        # 模型生成小学生形象；周岩没指定性别，画成不男不女）
        _STAGE_AGE = {
            "childhood": "8-10 year old Chinese primary school student",
            "juvenile": "13-15 year old Chinese middle school student",
            "youth": "16-18 year old Chinese high school student",
            "middle_age": "30-45 year old Chinese adult",
            "old_age": "60+ year old Chinese elderly",
        }
        # 从 description 启发式推年龄（避免依赖不存在的 stage_hint 列）
        _desc = asset_desc
        if any(k in _desc for k in ("高一", "高二", "高三", "高中生", "中学", "高中")):
            _stage = "youth"
        elif any(k in _desc for k in ("初一", "初二", "初三", "初中", "初中生")):
            _stage = "juvenile"
        elif any(k in _desc for k in ("小学", "小学生")):
            _stage = "childhood"
        elif any(k in _desc for k in ("中年", "三十", "四十", "五十")):
            _stage = "middle_age"
        elif any(k in _desc for k in ("老年", "老人", "六十", "七十")):
            _stage = "old_age"
        else:
            _stage = ""
        # 从 description 启发式推性别（中文"男/女"）
        _gender = ""
        if any(k in _desc for k in ("男生", "男高中生", "男孩", "少年男")):
            _gender = "male"
        elif any(k in _desc for k in ("女生", "女高中生", "女孩", "少女")):
            _gender = "female"
        # 身份卡显式字段优先（P1 提取时已锁定，比 description 启发式更准、更稳）
        _card_gender = (card.get("gender") or "").strip()
        if _card_gender:
            if _card_gender.startswith("男") or "male" in _card_gender.lower():
                _gender = "male"
            elif _card_gender.startswith("女") or "female" in _card_gender.lower():
                _gender = "female"

        _age_phrase = _STAGE_AGE.get(_stage, "Chinese young adult")
        # 身份卡显式年龄优先：把 "16-18 year old ..." 区间收敛为锁定值，保留学段上下文
        _card_age = (card.get("age") or "").strip()
        _m_age = re.search(r"(\d+)", _card_age)
        if _m_age:
            _n = _m_age.group(1)
            if _stage:
                _age_phrase = re.sub(r"\d+\s*-\s*\d+", _n, _STAGE_AGE[_stage])
            else:
                _age_phrase = f"{_n} year old Chinese person"
        _gender_phrase = f" {_gender}" if _gender else ""
        # 关键外貌：身份卡面部特征优先（脸型/肤色/眉眼/唇形），再补 description 前 60 字
        _card_face = (card.get("face_features") or "").strip()
        # 2026-09-18：只取身份卡面部特征，去掉 description 前 60 字（场景叙事会污染肖像一致性）
        _feat_phrase = _maybe_translate_en(_card_face)
        # 拼接
        parts = []
        # 关键：开头用"a photorealistic portrait of a [age] [gender] Chinese high school student named [name], [外貌特征]"
        # 这种结构化描述能强约束模型的年龄/性别/外貌
        parts.append("a photorealistic portrait of a" + _gender_phrase + " " + _age_phrase + " named " + name)
        if _feat_phrase:
            parts.append(_feat_phrase)
        # identity_card 字段（中文字段统一英文化，2026-09-18）
        if card.get("outfit"):
            parts.append("wearing " + _maybe_translate_en(card["outfit"]))
        if card.get("hairstyle"):
            parts.append(_maybe_translate_en(card["hairstyle"]) + " hairstyle")
        if card.get("body_type"):
            parts.append(_maybe_translate_en(card["body_type"]) + " body")
        # 景别/pose 模板
        parts.append(_KIND_PROMPTS.get(ref_kind, "front facing portrait"))
    elif asset_type == "scene":
        parts = [_KIND_PROMPTS_SCENE.get(ref_kind, _KIND_PROMPTS_SCENE["standard_portrait"])]
        if asset_prompt:
            # asset_prompt 提取阶段已是英文，直接用；不再机翻（机翻只用于前台中文展示，不喂生图）
            parts.append(_clean_prompt_lead(asset_prompt))
    elif asset_type == "prop":
        parts = [_KIND_PROMPTS_PROP.get(ref_kind, _KIND_PROMPTS_PROP["standard_portrait"])]
        if asset_prompt:
            parts.append(_clean_prompt_lead(asset_prompt))
    else:
        # 未知类型（如 voice）：保守走场景模板，禁止出人物
        parts = ["isolated object, no people, no characters, no humans", name]

    # 光线一致：统一来自 P0 M5 风格锚点（同一锚点 → 4 张 + 标准肖像光线一致）
    lighting_phrase, _ = _lighting_phrase(anchor)
    if lighting_phrase:
        parts.append(lighting_phrase)
    # Style 槽（Seedream 5.0 Pro 官方公式：用具体镜头/质感/分辨率词，2026-09-24）
    if asset_type == "role":
        parts.append(_STYLE_PHRASE_ROLE)
    elif asset_type == "scene":
        parts.append(_STYLE_PHRASE_SCENE)
    elif asset_type == "prop":
        parts.append(_STYLE_PHRASE_PROP)
    # 全局风格前缀已移除（2026-09-18 用户指正）：art_style/render_spec/color_palette 是中文，
    # 机翻塞给生图会走样（"半日闲"→"Half-day free"）。这些字段只在前台展示；
    # 生图风格一致性由提取阶段模型直接产英文 asset.prompt 保证。
    ct = (anchor or {}).get("color_temperature")
    if ct:
        parts.append("color temperature %dK" % int(ct))
    # Constraints 槽：角色一致性锁定（官方：身份锁定放提示词层 + 参考图层双重约束）
    if asset_type == "role":
        parts.append("character consistency, same appearance, identity locked")
    return ", ".join(p for p in parts if p)


_ONLINE_PROMPT_LIMIT = 480  # 火山 seedream 限制 500 字符，留 20 余量

# 在线截断必保留段（结构化升级 2026-09-24：风格/光线/一致约束是出片质感关键，
# 不能被长度保护砍掉；与中文招牌字同等优先级）
_CRITICAL_TAIL = (
    "cinematic photorealistic portrait", "studio product photography",
    "cinematic wide shot", "character consistency", "identity locked",
    "golden hour tone", "cool cinematic", "soft key light", "rim light",
    "color temperature", "warm cinematic",
    # 图生图身份锁段（定妆照/四视图/场景道具多角度：锁身份/锁场景/锁对象，不能砍）
    "SAME person", "keep the same location", "keep the exact same object",
)


def _truncate_for_online(prompt, limit=_ONLINE_PROMPT_LIMIT):
    """在线生图 prompt 长度保护：按句贪心截断。
    必保留段：含中文文字片段（招牌/木牌上的字）+ 风格/光线/一致约束段
    （Seedream 公式 Style/Lighting/Constraints 槽，2026-09-24）。
    关键段不占长度额度，其余英文段填满余量——保证主体在前、质感词在后都能在线生效。"""
    if not prompt or len(prompt) <= limit:
        return prompt
    # 按逗号/句号/分号切句
    import re as _re
    segs = [x.strip() for x in _re.split(r"[,;.]\s*", prompt) if x.strip()]
    kept = []
    total = 0
    for seg in segs:
        is_critical = bool(_CJK_RE.search(seg)) or any(k in seg for k in _CRITICAL_TAIL)
        add = (", " if kept else "") + seg
        if total + len(add) <= limit or is_critical:
            kept.append(seg)
            if not is_critical:
                total += len(add)  # 关键段不占额度，给后续段留空间
        # 非关键段超限就跳过
    return ", ".join(kept)


def _generate_one(asset_id, ref_kind, anchor=None, timeout=None, return_prompt=False,
                  workflow=None, init_image=None, emitter=None, engine="local", img_cfg=None):
    """生成单张参考图 + 提取 512 维向量 + 落库。返回 (ref_id, image_url, has_vector, render_plan[, prompt])。

    引擎 engine：local=本地 ComfyUI（默认，经 workflow_adapter 自动识别节点并注入参数）；
    online=在线模型（复用 online_img_gen 统一入口，复用同一身份卡提示词，向量缺失时诚实标记
    has_vector=False，绝不落库假向量）。

    工作流可自定义：优先用调用方传入的 workflow（参考图生成工作流），否则回退全局选定/内置默认；
    经 workflow_adapter 自动识别节点并注入提示词/种子/尺寸/LoRA，兼容 checkpoint / unet / LoRA / I2I。
    依赖缺失（ComfyUI 离线 / 底模不存在）时由底层抛错，不降级。
    render_plan：本次实际使用的模板/模型/节点/参数（供前台可视化后台生成过程，杜绝黑盒）。
    """
    if engine == "online":
        return _generate_one_online(asset_id, ref_kind, anchor=anchor, timeout=timeout,
                                    return_prompt=return_prompt, img_cfg=img_cfg, emitter=emitter,
                                    init_image=init_image)
    import random
    import features
    from features import workflow_adapter as wf_adapter
    if anchor is None:
        anchor = get_style_anchor_for_asset(asset_id)
    lighting_src = (anchor or {}).get("lighting") or "fallback_neutral"
    logger = __import__("logging").getLogger("reference_set")
    logger.info("[REF-LIGHTING] asset=%s kind=%s style_anchor_lighting=%s",
                asset_id, ref_kind, lighting_src)
    prompt = _build_prompt(asset_id, ref_kind, anchor)
    # 默认负向：避免低质/变形（缺失依赖由底层抛错，不降级）
    neg = _NEGATIVE_PROMPT_EN
    # 维度按资产类型与段位（场景基础图 16:9 横构图；角色 3:4；道具方图，2026-09-18）
    _atype = ""
    try:
        _c2 = get_conn()
        _r2 = _c2.execute("SELECT type FROM assets WHERE asset_id=?", (asset_id,)).fetchone()
        _atype = ((_r2["type"] or "").strip().lower()) if _r2 else ""
        _c2.close()
    except Exception:
        pass
    w, h = _dims_for(_atype, ref_kind, "local")
    if workflow is None:
        workflow = wf_adapter.get_reference_workflow()
    analysis = wf_adapter.analyze_workflow(workflow)
    intent = {
        "prompt": prompt, "negative": neg,
        "seed": random.randint(0, 2**32 - 1), "steps": 28, "cfg": 8.5,
        "width": w, "height": h, "init_image": init_image,
    }
    adapted, render_plan = wf_adapter.apply_intent(
        workflow, intent, analysis, template_name=wf_adapter.get_reference_workflow_name())
    local = wf_adapter.run_adapted_workflow(
        adapted, REF_OUT, timeout=timeout, init_image_path=init_image,
        emitter=emitter, label="生成参考图(%s)" % ref_kind)
    image_url = _persist_reference_image(asset_id, ref_kind, local)
    # 提取 512 维身份向量：缺 insightface / 无脸（场景/道具无人脸）→ 诚实上浮 has_vector=False
    # （绝不落库假向量；与 _generate_one_online 同一红线，由导演校验 review 兜底）
    has_vector = True
    fv_b64 = None
    try:
        vec = features.extract_face_vector(local)
        fv_b64 = _encode_vector(vec)
    except Exception as vec_err:  # noqa: BLE001
        has_vector = False
        logger.warning("[REF-LOCAL-VEC] asset=%s kind=%s 向量提取失败（诚实标记无向量）: %s",
                       asset_id, ref_kind, vec_err)
    ref_id = _store_reference_retry(asset_id, ref_kind, image_url, fv_b64)
    if return_prompt:
        return ref_id, image_url, has_vector, render_plan, prompt
    return ref_id, image_url, has_vector, render_plan


def _local_image_to_data_url(path):
    """本地参考图 → 平台要求的 data URL：`data:image/<fmt>;base64,<b64>`（<fmt> 必须小写）。

    链式图生图时上一段的产物是本地文件，在线平台访问不到，必须内嵌为 base64 随请求发出。
    官方约束（《图片生成（Seedream 系列模型）》）：格式 png/jpeg（4.0+ 另支持 webp/bmp/tiff/gif）、
    宽高 > 14px、总像素 ≤ 6000x6000、大小 ≤ 10MB。超限一律诚实抛错，绝不静默降级成文生图
    （否则「以为是图生图、实际是重新脑补」，正是角色变脸的根因）。
    """
    if not path or not os.path.isfile(path):
        raise RuntimeError("图生图参考图不存在：%s" % path)
    size = os.path.getsize(path)
    if size > 10 * 1024 * 1024:
        raise RuntimeError("图生图参考图 %.1fMB 超过平台 10MB 上限：%s" % (size / 1048576.0, path))
    ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
    if ext == "jpeg":
        ext = "jpg"
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        if w <= 14 or h <= 14 or w * h > 6000 * 6000:
            raise RuntimeError(
                "图生图参考图尺寸 %dx%d 超出平台限制（宽高>14px、总像素≤6000x6000）" % (w, h))
    except ImportError:
        pass  # 无 Pillow 时跳过尺寸预检，由平台侧校验
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return "data:image/%s;base64,%s" % (ext, b64)


def _download_online_image(url, asset_id, ref_kind, timeout=None):
    """下载在线模型返回的图片 URL 到本地临时文件（供向量提取 + 落盘）。失败抛错（诚实，不降级）。"""
    import urllib.request
    os.makedirs(REF_OUT, exist_ok=True)
    tmp = os.path.join(REF_OUT, "ref-%s-%s-online-%s.tmp.png" % (asset_id, ref_kind, uuid.uuid4().hex[:8]))
    req = urllib.request.Request(url, headers={"User-Agent": "manju-agent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout or 120) as resp:
            data = resp.read()
    except Exception as e:
        raise RuntimeError("在线图片下载失败：%s" % e)
    if not data:
        raise RuntimeError("在线图片下载为空")
    with open(tmp, "wb") as f:
        f.write(data)
    return tmp


def _generate_one_online(asset_id, ref_kind, anchor=None, timeout=None, return_prompt=False,
                         img_cfg=None, emitter=None, init_image=None, step_index=0):
    """在线模型生成单张参考图 + 诚实提取向量 + 落库。

    复用 online_img_gen 统一入口（provider/apiBase/apiKey/model 缺省时从设置
    modelSettings.img.online 补全）；生成后下载到本地 → 落盘 → insightface 提取向量
    （在线图可能无真人脸 → has_vector=False 诚实标记，绝不落库假向量）→ 幂等 upsert。
    返回 (ref_id, image_url, has_vector, render_plan[, prompt])，与 _generate_one 签名一致。

    init_image：图生图输入（本地绝对路径）。ref_kind ∈ I2I_KINDS 时**必须**提供，
    缺失即抛错——静默退化成文生图等于让模型重新脑补一张脸，正是角色变脸的根因。
    step_index：链式生成中的步骤序号（供前台步骤级进度）。
    """
    import features
    from online_img_gen import online_generate_image, get_img_online_config
    logger = __import__("logging").getLogger("reference_set")
    if anchor is None:
        anchor = get_style_anchor_for_asset(asset_id)
    prompt = _build_prompt(asset_id, ref_kind, anchor)
    prompt = _truncate_for_online(prompt)  # 在线平台 500 字符上限保护
    neg = _NEGATIVE_PROMPT_EN
    # 尺寸按资产类型与段位（场景基础图 16:9；角色保持竖版；道具方图，2026-09-18）
    _atype = ""
    try:
        _c2 = get_conn()
        _r2 = _c2.execute("SELECT type FROM assets WHERE asset_id=?", (asset_id,)).fetchone()
        _atype = ((_r2["type"] or "").strip().lower()) if _r2 else ""
        _c2.close()
    except Exception:
        pass
    w, h = _dims_for(_atype, ref_kind, "online")
    cfg = img_cfg or {}
    default_cfg = get_img_online_config()
    provider = cfg.get("provider") or default_cfg.get("provider") or "openai"
    api_base = (cfg.get("apiBase") or default_cfg.get("apiBase") or "").strip()
    api_key = (cfg.get("apiKey") or default_cfg.get("apiKey") or "").strip()
    model = (cfg.get("model") or default_cfg.get("model") or "").strip()
    model_label = "在线模型(%s)" % (model or provider)
    # 图生图阶段：上一段产物是本地文件，在线平台访问不到 → 内嵌为 data URL 随请求发出
    image_data_url = None
    if ref_kind in I2I_KINDS:
        if not init_image:
            raise RuntimeError(
                "%s 属于图生图阶段，必须提供上一段产物作为参考图，"
                "缺失会让模型重新脑补角色外观（禁止静默退化为文生图）"
                % REF_KIND_LABELS.get(ref_kind, ref_kind))
        image_data_url = _local_image_to_data_url(init_image)
    if emitter is not None:
        emitter.step(step_index,
                     "生成%s（%s）" % (ref_kind_label(_atype, ref_kind),
                                    "图生图" if image_data_url else "文生图"),
                     model=model_label)
    result, err = online_generate_image({
        "provider": provider, "apiBase": api_base, "apiKey": api_key, "model": model,
        "prompt": prompt, "negative": neg, "width": w, "height": h, "count": 1,
        "image": image_data_url,
    })
    if err:
        raise RuntimeError("在线模型生成失败：%s" % (err.get("error") or err.get("message") or str(err)))
    images = (result or {}).get("images") or []
    if not images:
        raise RuntimeError("在线模型未返回图片")
    url = images[0].get("url")
    if not url:
        raise RuntimeError("在线模型返回的图片缺少 URL")
    local = _download_online_image(url, asset_id, ref_kind, timeout=timeout)
    try:
        image_url = _persist_reference_image(asset_id, ref_kind, local)
        # 向量诚实提取：在线模型图可能非真人脸（无 insightface 可检测人脸）→ has_vector=False，
        # 绝不落库假向量（与本地生成同一红线：缺向量诚实标记，由导演校验 review 兜底）。
        has_vector = True
        fv_b64 = None
        try:
            vec = features.extract_face_vector(local)
            fv_b64 = _encode_vector(vec)
        except Exception as vec_err:  # noqa: BLE001
            has_vector = False
            logger.warning("[REF-ONLINE-VEC] asset=%s kind=%s 向量提取失败（诚实标记无向量）: %s",
                           asset_id, ref_kind, vec_err)
        ref_id = _store_reference_retry(asset_id, ref_kind, image_url, fv_b64)
    finally:
        try:
            os.remove(local)
        except OSError:
            pass
    plan = {
        "engine": "online", "provider": provider, "model": model or "",
        "template_name": "在线模型", "nodes": ["online_image_gen"],
        "width": w, "height": h, "positive": prompt, "negative": neg,
    }
    if return_prompt:
        return ref_id, image_url, has_vector, plan, prompt
    return ref_id, image_url, has_vector, plan


def _zh_original(asset_id):
    """提示词中文原材料（供前端弹窗对照阅读，非模型输入；不翻译）。"""
    import features
    conn = get_conn()
    try:
        arow = conn.execute(
            "SELECT type, name, prompt, consistency_sentence FROM assets WHERE asset_id=?", (asset_id,)
        ).fetchone()
        card = features.get_identity_card(conn, asset_id) or {}
    finally:
        conn.close()
    if not arow:
        return ""
    t = (arow["type"] or "").strip().lower()
    segs = []
    if t == "role":
        if card.get("face_features"): segs.append("面部特征：" + card["face_features"])
        if card.get("outfit"): segs.append("服装：" + card["outfit"])
        if card.get("hairstyle"): segs.append("发型：" + card["hairstyle"])
        if card.get("body_type"): segs.append("体型：" + card["body_type"])
    if arow["prompt"]: segs.append("描述：" + arow["prompt"])
    if arow["consistency_sentence"]: segs.append("一致性：" + arow["consistency_sentence"])
    return "\n".join(segs)

def build_prompt_preview(asset_id):
    """现场拼装链式 6 段的提示词预览（纯 DB 读，零外部依赖）。

    用途：GET reference-set 端点透出「一键生成实际会喂给图像模型的提示词」，
    让用户在生成前后都能看到身份卡如何被消费（服装/发型/体型逐字锚定）。
    只预览 CHAIN_KINDS（基础设定图→定妆照→四视图）；overview 是本地拼接产物，
    不经过模型，故无提示词。
    """
    anchor = get_style_anchor_for_asset(asset_id)
    zh = _zh_original(asset_id)
    return {
        kind: {
            "prompt": _build_prompt(asset_id, kind, anchor=anchor),
            "negative": _NEGATIVE_PROMPT_EN,
            "zh": zh,
        }
        for kind in CHAIN_KINDS
    }


def generate_standard_portrait(asset_id, timeout=240, emitter=None, return_prompt=False, workflow=None,
                               engine="local", img_cfg=None):
    """生成标准肖像（正面中性表情）。返回 (ref_id, image_url, has_vector, render_plan[, prompt])。光线来自风格锚点。

    engine：local=本地 ComfyUI / online=在线模型（img_cfg 传 {provider, apiBase?, apiKey?, model}，缺省从设置补全）。
    emitter：ProgressEmitter 步骤级进度（步骤 0「生成标准肖像」；最终 done 由队列消费者收尾）。
    render_plan：本次实际使用的模板/模型/节点/参数（随步骤事件透出，供前台可视化）。
    """
    model_label = "在线模型" if engine == "online" else "ComfyUI"
    if emitter is not None:
        emitter.step(0, "生成标准肖像", model=model_label)
    anchor = get_style_anchor_for_asset(asset_id)
    res = _generate_one(asset_id, "standard_portrait", anchor=anchor, timeout=timeout,
                        return_prompt=return_prompt, workflow=workflow, emitter=emitter,
                        engine=engine, img_cfg=img_cfg)
    ref_id, image_url, has_vector, plan = res[:4]
    if emitter is not None:
        # 二次 step：把本次实际使用的模板/模型/节点/参数写入事件 meta，供前台可视化
        emitter.step(0, "生成标准肖像", model=model_label, meta=plan)
    if return_prompt:
        return ref_id, image_url, has_vector, plan, res[4]
    return ref_id, image_url, has_vector, plan


def generate_reference_set(asset_id, timeout=None, emitter=None, return_prompt=False, workflow=None,
                           engine="local", img_cfg=None):
    """生成 4 张参考图（front/three_quarter/expression/full_body，光线一致）。

    返回 {asset_id, items:[{ref_kind, image_url, has_vector}], failed:[...], prompts?}。
    任一图失败（ComfyUI 离线/权重缺失/在线模型报错）时记录到 failed 并继续其余，
    最终若有失败则抛 RuntimeError 汇总（诚实告知，不假装全成功）。

    光线一致：一次解析风格锚点并下传 4 张 + 标准肖像，杜绝各自写死。
    engine：local=本地 ComfyUI / online=在线模型（img_cfg 传 {provider, apiBase?, apiKey?, model}，缺省从设置补全）。
    emitter：ProgressEmitter 步骤级进度（步骤 1「生成参考图集(4张)」；每张内含 512 维向量提取）。
    workflow：参考图生成工作流（可自定义/可切换）；None 时回退全局选定/内置默认。
    timeout：兼容参数——ComfyUI 执行中的任务不做超时截断，仅任务执行失败/ComfyUI
    断联才报错（见 layer0.comfyui_service.wait_for_output）。
    return_prompt=True 时返回值附 prompts: {ref_kind: 实际提示词}（供端点透出，杜绝黑盒）。
    """
    model_label = "在线模型" if engine == "online" else "ComfyUI"
    if emitter is not None:
        emitter.step(1, "生成参考图集(4张)", model=model_label)
    anchor = get_style_anchor_for_asset(asset_id)
    items = []
    failed = []
    prompts = {}
    plans = []
    for kind in SET_KINDS:
        try:
            ret = _generate_one(asset_id, kind, anchor=anchor, timeout=timeout,
                                return_prompt=return_prompt, workflow=workflow, emitter=emitter,
                                engine=engine, img_cfg=img_cfg)
            ref_id, image_url, has_vector, plan = ret[:4]
            plans.append(plan)
            items.append({"ref_kind": kind, "image_url": image_url, "has_vector": has_vector})
            if return_prompt:
                prompts[kind] = ret[4]
        except Exception as e:
            failed.append({"ref_kind": kind, "error": str(e)})
    if emitter is not None:
        # 把本次实际使用的模板/模型/节点/参数写入事件 meta，供前台可视化（4 张共用同一工作流）
        emitter.step(1, "生成参考图集(4张)", model=model_label,
                     meta=(plans[0] if plans else None))
    if failed:
        raise RuntimeError(
            "参考图集部分生成失败（%d/%d）：%s"
            % (len(failed), len(SET_KINDS), "; ".join("%s:%s" % (f["ref_kind"], f["error"]) for f in failed))
        )
    out = {"asset_id": asset_id, "items": items, "failed": failed, "plans": plans}
    if return_prompt:
        out["prompts"] = prompts
    return out


def generate_reference_chain(asset_id, emitter=None, img_cfg=None, engine="online",
                             timeout=None, return_prompt=False):
    """链式生成角色参考图：基础设定图 → 定妆照 → 四视图（串行图生图，在线模型）。

    为什么必须串行：定妆照要以基础设定图为参考、四视图要以定妆照为参考，
    后一段的输入就是前一段的产物，**天然无法并行**。旧实现「一次性并行 5 张」彼此
    毫无关联，一致性只能靠提示词文字描述，角色极易变脸——本次重构修的正是这个根因。

    步骤（每步完成即落库，已成功的部分不会因后续失败而丢失）：
      0 基础设定图（文生图，按角色卡身份卡生成，含角色全部设定）
      1 定妆照   （图生图 ← 基础设定图）
      2 正面半身 （图生图 ← 定妆照）
      3 正面全身 （图生图 ← 定妆照）
      4 侧面全身 （图生图 ← 定妆照）
      5 背面全身 （图生图 ← 定妆照）   四视图背景统一纯白

    失败策略：基础设定图 / 定妆照失败 → 后续段全部依赖它，中断并抛错；
    单个视图失败 → 其余视图互不影响，继续生成，最后汇总 failed 诚实上浮。

    返回 {asset_id, items, plans, prompts?, failed}
    """
    anchor = get_style_anchor_for_asset(asset_id)
    # 本地 ComfyUI 分支：图生图必须配 I2I 工作流（LoadImage→VAEEncode）。
    # 用纯文生图工作流时 init_image 会被 apply_intent 静默忽略 → 退化成重新脑补一张脸，
    # 正是本次要消灭的变脸根因，故在此硬性校验，绝不假装跑了图生图。
    _local_wf = None
    if engine != "online":
        from features import workflow_adapter as _wf
        _local_wf = _wf.get_reference_workflow()
        _mode = ((_wf.analyze_workflow(_local_wf).get("latent") or {}).get("mode") or "未知")
        if _mode != "i2i":
            raise RuntimeError(
                "链式参考图生成的图生图段需要 I2I 工作流（含 LoadImage→VAEEncode），"
                "当前参考图工作流是 %s 模式，参考图会被丢弃导致角色变脸。"
                "请到「设置 → 模板」改选 I2I 工作流，或把生成引擎选为「在线模型」。"
                % _mode)
    # 查资产类型用于按类型显示段名（道具/场景不用"定妆照"）
    _chain_atype = ""
    try:
        _c = get_conn()
        _r = _c.execute("SELECT type FROM assets WHERE asset_id=?", (asset_id,)).fetchone()
        _chain_atype = ((_r["type"] or "").strip().lower()) if _r else ""
        _c.close()
    except Exception:
        pass
    items, prompts, plans, failed = [], {}, [], []
    base_local = None      # 基础设定图本地路径（定妆照的输入）
    styling_local = None   # 定妆照本地路径（四视图的输入）

    for idx, kind in enumerate(CHAIN_KINDS):
        _t_seg = time.time()
        _klabel = ref_kind_label(_chain_atype, kind)
        _seg_eng = "在线模型" if engine == "online" else "ComfyUI"
        if kind == "standard_portrait":
            init_image = None
        elif kind == "styling":
            init_image = base_local
        else:
            init_image = styling_local  # 四视图一律以定妆照为参考，不用上一张视图
        # 守卫：图生图段拿不到上游产物就中止，绝不退化成文生图（那等于重新脑补一张脸）
        if kind in I2I_KINDS and not init_image:
            failed.append({
                "ref_kind": kind,
                "error": "%s 缺少图生图参考图（上游产物未落盘）" % REF_KIND_LABELS.get(kind, kind)})
            break
        try:
            _seg_prompt = ""
            try:
                _seg_prompt = _build_prompt(asset_id, kind, anchor=anchor) or ""
            except Exception:
                _seg_prompt = ""
            if emitter is not None:
                emitter.log("[段%d/%d] %s · %s · 请求发出 → 引擎=%s · Prompt %d 字"
                            % (idx + 1, len(CHAIN_KINDS), _klabel,
                               "文生图" if kind == "standard_portrait" else "图生图",
                               _seg_eng, len(_seg_prompt)))
            if engine == "online":
                ret = _generate_one_online(
                    asset_id, kind, anchor=anchor, timeout=timeout, return_prompt=True,
                    img_cfg=img_cfg, emitter=emitter, init_image=init_image, step_index=idx)
            else:
                # 本地 ComfyUI：走已校验的 I2I 工作流（workflow_adapter 自动注入 init_image）
                ret = _generate_one(
                    asset_id, kind, anchor=anchor, timeout=timeout, return_prompt=True,
                    workflow=_local_wf, init_image=init_image, engine=engine, emitter=emitter)
            ref_id, image_url, has_vector, plan = ret[:4]
            plans.append(plan)
            items.append({"ref_kind": kind, "image_url": image_url, "has_vector": has_vector,
                          "ref_id": ref_id})
            if emitter is not None:
                emitter.log("[段%d/%d] ✅ %s 完成 · %.1fs · 图已落库"
                            % (idx + 1, len(CHAIN_KINDS), _klabel, time.time() - _t_seg))
            if return_prompt:
                prompts[kind] = ret[4]
            local = resolve_ref_local_path(image_url)
            if kind == "standard_portrait":
                base_local = local
            elif kind == "styling":
                styling_local = local
        except Exception as e:
            if emitter is not None:
                emitter.log("[段%d/%d] ❌ %s 失败：%s"
                            % (idx + 1, len(CHAIN_KINDS), _klabel, str(e)[:220]))
            failed.append({"ref_kind": kind,
                           "error": "%s：%s" % (REF_KIND_LABELS.get(kind, kind), e)})
            # 基础设定图 / 定妆照是后续全部步骤的输入，失败即无以为继
            if kind in ("standard_portrait", "styling"):
                break
            continue
    if failed:
        raise RuntimeError(
            "参考图链式生成失败（%d/%d）：%s"
            % (len(failed), len(CHAIN_KINDS),
               "; ".join("%s:%s" % (f["ref_kind"], f["error"]) for f in failed))
        )
    out = {"asset_id": asset_id, "items": items, "failed": failed, "plans": plans}
    if return_prompt:
        out["prompts"] = prompts
    return out


def _paste_contain(canvas, src_path, x, y, box_w, box_h):
    """把 src 等比缩放后居中粘贴进 canvas 的 (x,y,box_w,box_h) 区域（不裁切、不变形）。"""
    from PIL import Image
    try:
        _resample = Image.Resampling.LANCZOS
    except AttributeError:  # Pillow < 9.1
        _resample = Image.LANCZOS
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        iw, ih = im.size
        scale = min(box_w / float(iw), box_h / float(ih))
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        im2 = im.resize((nw, nh), _resample)
        canvas.paste(im2, (x + (box_w - nw) // 2, y + (box_h - nh) // 2))


def build_overview_image(asset_id, canvas_w=1920, canvas_h=1080):
    """本地拼接 16:9 角色设定总览图（**不调用模型**，纯 Pillow）。

    用户要求：四视图出完、确认角色卡无问题后再拼一张总览图，不额外消耗额度。
    布局沿用业界 character sheet 惯例（教程「左侧主图，右侧依次排列各视图」）：
      左侧 40% = 定妆照（缺则回退基础设定图）；右侧 60% = 四视图横排。

    落库为 ref_kind='overview'（face_vector 留空：合图含多张人脸，提取单一身份向量无意义）。
    返回 image_url。
    """
    from PIL import Image
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT ref_kind, image_url FROM asset_reference_set WHERE asset_id=?",
            (asset_id,)).fetchall()
    finally:
        conn.close()
    paths = {}
    for r in rows:
        p = resolve_ref_local_path(r["image_url"] or "")
        if p:
            paths[r["ref_kind"]] = p
    view_paths = [paths[k] for k in VIEW_KINDS if k in paths]
    main_kind = ("styling" if "styling" in paths
                 else ("standard_portrait" if "standard_portrait" in paths else None))
    if not view_paths and not main_kind:
        raise RuntimeError("无可用的参考图，无法拼接设定总览图")

    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    x0 = 0
    if main_kind:
        main_w = int(canvas_w * 0.4)
        _paste_contain(canvas, paths[main_kind], 0, 0, main_w, canvas_h)
        x0 = main_w
    cells = view_paths or ([paths[main_kind]] if main_kind else [])
    if cells:
        cell_w = (canvas_w - x0) // len(cells)
        for i, p in enumerate(cells):
            _paste_contain(canvas, p, x0 + i * cell_w, 0, cell_w, canvas_h)

    os.makedirs(REF_OUT, exist_ok=True)
    fname = "ref-%s-%s.png" % (asset_id, OVERVIEW_KIND)
    dest = os.path.join(REF_OUT, fname)
    canvas.save(dest, "PNG")
    image_url = "/file?name=" + fname
    conn = get_conn()
    try:
        _store_reference_retry(asset_id, OVERVIEW_KIND, image_url, None)
        conn.commit()
    finally:
        conn.close()
    return image_url


def load_reference_image_by_kind(asset_id, ref_kind):
    """取指定类型参考图的本地绝对路径（缺失返回 None）。

    与 load_reference_image（只取标准肖像）区分：链式生成里每一段都要按类型取上游产物。
    """
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT image_url FROM asset_reference_set WHERE asset_id=? AND ref_kind=? LIMIT 1",
            (asset_id, ref_kind)).fetchone()
    finally:
        conn.close()
    if not row or not row["image_url"]:
        return None
    return resolve_ref_local_path(row["image_url"])


def upstream_init_image(asset_id, ref_kind):
    """解析该类型图生图所需的输入图：styling ← 基础设定图；四视图 ← 定妆照。

    用于「重生成单张」——用户只想重画不满意的那一张，仍需以对应上游图为参考，
    否则会退化成文生图重新脑补一张脸（正是要避免的）。上游缺失返回 None（由调用方报错）。
    """
    if ref_kind not in I2I_KINDS:
        return None
    upstream = "standard_portrait" if ref_kind == "styling" else "styling"
    return load_reference_image_by_kind(asset_id, upstream)


def regenerate_one(asset_id, ref_kind, timeout=None, return_prompt=False,
                   engine="local", img_cfg=None):
    """重生成单张参考图 / 标准肖像（按 ref_kind，幂等覆盖）。

    图生图类型（styling / 四视图）自动取对应上游产物作为参考图：
      styling ← 基础设定图；四视图 ← 定妆照。
    上游缺失时诚实报错，绝不静默退化成文生图。

    返回 {ref_id, image_url, has_vector}（return_prompt=True 时 4 元组，末位为实际提示词）。
    依赖缺失时诚实上浮（模型不可用 / insightface 缺失 / 未知 ref_kind），绝不落库假向量。
    """
    if ref_kind not in REF_KINDS:
        raise ValueError(
            "未知参考图类型: %s（可选：%s）" % (ref_kind, ", ".join(REF_KINDS))
        )
    anchor = get_style_anchor_for_asset(asset_id)
    init_image = upstream_init_image(asset_id, ref_kind)
    if ref_kind in I2I_KINDS and not init_image:
        raise RuntimeError(
            "重生成%s需要先有%s作为参考图，请先一键生成参考图"
            % (REF_KIND_LABELS.get(ref_kind, ref_kind),
               REF_KIND_LABELS.get("standard_portrait" if ref_kind == "styling" else "styling"))
        )
    return _generate_one(asset_id, ref_kind, anchor=anchor, timeout=timeout,
                         return_prompt=return_prompt, init_image=init_image,
                         engine=engine, img_cfg=img_cfg)


def resolve_ref_local_path(image_url):
    """把 /file?name=xxx 解析为本地真实存在的图片绝对路径（镜像 main.py /file 落盘解析）。

    候选根目录（与 /file 端点一致）：
      - REF_OUT（server/outputs/references，参考图主落盘）
      - server/server/outputs（历史兼容）
      - server/.uploads（上传兼容）
    文件真实存在 → 返回绝对路径；URL 非法 / 文件缺失 → None。
    用途：get_reference_set 据此做「最基本的校验」——有向量但图不存在时不得谎报 512维✓。
    """
    if not image_url:
        return None
    name = image_url.split("name=", 1)[-1] if "name=" in image_url else image_url
    name = os.path.basename(name.split("&", 1)[0])
    if not name:
        return None
    # 候选根目录必须与 /file 端点（main.py + web_app.py）完全一致，
    # 否则「后端判定有图」与「浏览器实际加载」会不一致。
    repo_root = os.path.dirname(_BASE)  # manju_agent 仓库根
    candidates = [
        REF_OUT,                                        # server/outputs/references（参考图主落盘）
        os.path.join(repo_root, "outputs"),             # 仓库根 outputs
        os.path.join(repo_root, ".uploads"),            # 仓库根 .uploads
        os.path.join(repo_root, "server", "outputs"),   # server/outputs
        os.path.join(repo_root, "server", ".uploads"),  # server/.uploads
    ]
    for d in candidates:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def copy_ref_image_named(src_image_url, new_name):
    """通用实体复制：把源参考图文件落到 REF_OUT/<new_name>（跨项目 / 跨机导入用）。

    源文件缺失（跨机未带文件 / 半落库）→ 返回 ''（诚实：无图，待新机重新生成），
    绝不指向源文件造成「共享引用」破坏实体复制红线。复制失败（权限等）→ 同样返回 ''。
    """
    src = resolve_ref_local_path(src_image_url)
    if not src:
        return ""
    os.makedirs(REF_OUT, exist_ok=True)
    fname = os.path.basename(new_name)
    dest = os.path.join(REF_OUT, fname)
    try:
        import shutil
        shutil.copyfile(src, dest)
    except OSError:
        return ""
    return "/file?name=" + fname


def copy_ref_image_to_asset(src_image_url, new_asset_id, ref_kind):
    """跨项目 / 跨机导入时实体复制参考图：源 → REF_OUT/ref-<new_asset_id>-<ref_kind>.png。"""
    return copy_ref_image_named(src_image_url, "ref-%s-%s.png" % (new_asset_id, ref_kind))


def get_reference_set(conn, asset_id):
    """读取角色参考图集（含标准肖像共 5 张 + 每张向量状态）。返回按 ref_kind 排序的列表。

    基本校验（用户红线：最基本的校验）：has_vector 仅在「存在 512 维向量 base64 且
    对应图片文件真实存在于磁盘」时为真。任何「向量在库但图片缺失」的情形
    （跨机 / 跨项目导入未带文件、生成半落库、文件被误删）一律：
      - has_vector=False（不谎报 512维✓）
      - image_missing=True（前端明确提示「图片缺失，需重新生成」）
    仅判定图片存在性，不触碰 ComfyUI / insightface，零外部依赖。
    """
    rows = conn.execute(
        "SELECT ref_id, ref_kind, image_url, face_vector, created_at "
        "FROM asset_reference_set WHERE asset_id=?", (asset_id,)
    ).fetchall()
    out = []
    for r in rows:
        fv = r["face_vector"]
        image_url = r["image_url"] or ""
        image_exists = resolve_ref_local_path(image_url) is not None
        has_vector = bool(fv) and image_exists
        out.append({
            "ref_id": r["ref_id"],
            "ref_kind": r["ref_kind"],
            "image_url": image_url,
            "has_vector": has_vector,
            "image_exists": image_exists,
            "image_missing": bool(fv) and not image_exists,
            "created_at": r["created_at"],
        })
    order = {k: i for i, k in enumerate(REF_KINDS)}
    out.sort(key=lambda x: order.get(x["ref_kind"], 99))
    return out


def load_reference_image(asset_id):
    """P0 依赖（手册 §0.3）：返回角色标准肖像的本地文件路径，供 IP-Adapter 作 image 输入。

    主源：独立 standard_portrait 表（手册 §4）；缺记录回退 asset_reference_set
    (ref_kind='standard_portrait')（向后兼容 / 未回填数据）。
    输入：asset_id → 处理：解析 image_path(/file?name=) → server/outputs/references/ 本地文件 →
    输出：本地绝对路径；无标准肖像 / 文件不存在返回 None（诚实，不静默降级）。
    """
    try:
        import db
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT image_path FROM standard_portrait WHERE asset_id=? LIMIT 1",
                (asset_id,)).fetchone()
            if row and row["image_path"]:
                url = row["image_path"]
            else:
                row2 = conn.execute(
                    "SELECT image_url FROM asset_reference_set "
                    "WHERE asset_id=? AND ref_kind='standard_portrait' LIMIT 1", (asset_id,)
                ).fetchone()
                url = row2["image_url"] if row2 else None
        finally:
            conn.close()
        if not url:
            return None
        fname = url.split("name=", 1)[-1] if "name=" in url else url
        local = os.path.join(REF_OUT, os.path.basename(fname))
        if os.path.isfile(local):
            return local
        return None
    except Exception:
        return None


def get_standard_portrait_url(asset_id):
    """读取已生成的标准肖像 image_url（供 inject_consistency 作 i2v 首帧）。

    主源：独立 standard_portrait 表（手册 §4）；缺记录回退 asset_reference_set
    （向后兼容 / 未回填数据）。尚未生成标准肖像 → 诚实返回 None。
    """
    try:
        import db
        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT image_path FROM standard_portrait WHERE asset_id=? LIMIT 1",
                (asset_id,)).fetchone()
            if row and row["image_path"]:
                return row["image_path"]
            row2 = conn.execute(
                "SELECT image_url FROM asset_reference_set "
                "WHERE asset_id=? AND ref_kind='standard_portrait' LIMIT 1", (asset_id,)
            ).fetchone()
            return row2["image_url"] if row2 else None
        finally:
            conn.close()
    except Exception:
        return None
