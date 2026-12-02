# -*- coding: utf-8 -*-
"""在线视频生成（按平台分化协议）—— 解决「分镜编排页选在线视频模型却仍走本地 ComfyUI」问题。

与 online_img_gen（在线图片）并列；video.online 配置由 Settings.vue 的 modelSettings.video.online 提供：
    {provider, baseUrl, apiKey, model}

协议按 provider 分化（对齐 online_img_gen 的 ONLINE_IMAGE_PROVIDERS 思路）：
  - volcano（火山引擎豆包 Seedance，本项目默认）：
      1) 提交  POST {base}/api/v3/contents/generations/tasks
              body={"model","content":[{"type":"text","text":prompt}],
                     "duration","ratio","resolution","seed","watermark","generate_audio"}
              -> {"id": task_id}
      2) 轮询  GET .../contents/generations/tasks/{task_id}
              -> status: queued/running/succeeded/failed/expired；成功 content.video_url
      3) 下载  video_url -> 本地 mp4
  - 其他（OpenAI 兼容异步，通用 fallback）：
      提交 POST {base}/video/submissions  body={"model","prompt","size","duration","seed"}
      轮询 GET {submit}/{task_id}；成功取 output.video_url / results / data

未配置（baseUrl/apiKey/model 缺失）时如实返回 fail，绝不静默降级本地（诚实原则 REDUN-01/LOG-02）。
"""
import base64
import json
import os
import re
import time
import logging
import urllib.request
import urllib.error

logger = logging.getLogger("ai_local.online_video")

# 在线视频模型名标记（用于提示 / 日志识别，不做静默分流依据——分歧只看显式 engine）
ONLINE_VIDEO_MODEL_MARKERS = (
    "seedance", "kling", "jimeng", "vidu", "cogvideo", "cogvideox",
    "wanx", "wan",                      # wanx 老命名 + wan2-* 新命名（如 wan2-1-14b-i2v-250225）
    "hunyuan-video", "sora", "minimax", "pika", "runway", "genmo", "ltx",
)

_DONE_STATES = {"succeed", "succeeded", "success", "completed", "complete",
                "done", "finished", "ok", "ready"}
_FAILED_STATES = {"failed", "fail", "error", "canceled", "cancelled", "expired"}

_RESOLUTION_SIZE = {
    "480p": "854x480",
    "720p": "1280x720",
    "1080p": "1920x1080",
}

# 在线视频平台预设（对齐 online_img_gen.ONLINE_IMAGE_PROVIDERS，协议按 provider 分化）
ONLINE_VIDEO_PROVIDERS = {
    "volcano": {
        "name": "火山引擎（豆包Seedance）",
        "endpoint": "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks",
        "format": "volcano",
        "note": "需在火山引擎控制台开通豆包Seedance模型服务，获取 API Key",
    },
    "openai": {
        "name": "OpenAI 兼容（通用）",
        "endpoint": "",
        "format": "openai",
        "note": "任意兼容 OpenAI 异步视频协议（/video/submissions）的端点，自行填写地址",
    },
}

# 各平台在线视频模型默认推荐（远程拉取失败时作为兜底，保证下拉框可用）
# 以火山方舟 /api/v3/models 实际返回为准（2026-08 核对）：
#   老模型 doubao-seedance-1-5-pro-251215 已转 Retiring（提交报
#   InvalidEndpointOrModel.NotFound），故不再作为首选兜底。
_ONLINE_VIDEO_MODEL_FALLBACKS = {
    "volcano": [
        "doubao-seedance-1-0-pro-fast-251015",
        "doubao-seedance-2-0-260128",
        "doubao-seedance-2-0-fast-260128",
        "doubao-seedance-2-0-mini-260615",
        "doubao-seedance-1-0-pro-250528",
    ],
    "openai": [],
}

# 分镜编排页 MODEL_OPTIONS 的「云端命名」在在线引擎下需映射到火山方舟真实模型 ID：
#   本地引擎由 ComfyUI 等价替代（见 resolve_engine 注释），
#   在线引擎必须提交真实模型 ID（火山不识别 seedance-2.0-pro 这类抽象名，否则报 model not found）。
# 注意：方舟各模型会随版本下线/退役，别名须指向账号实际可调用的模型，
#   否则用户点「生成视频」会收到 InvalidEndpointOrModel.NotFound。
# 注意：方舟模型需账号逐个开通，未开通时提交返回 ModelNotOpen(404)，
#   且 /models 列表**不区分**已开通/未开通（130 个模型里多数只是可见），
#   只能以实际提交结果为准。2026-08 实测本账号仅 doubao-seedance-1-0-pro-fast-251015
#   可成功创建任务（返回 cgt-* id），2.x 系列均 ModelNotOpen，故别名统一指向它。
# 分镜编排页 MODEL_OPTIONS 的「云端命名」在在线引擎下需映射到火山方舟真实模型 ID：
#   在线引擎必须提交真实模型 ID（火山不识别 seedance-2.0-pro 这类抽象名，否则报 model not found）。
# 注意：方舟模型需账号逐个开通，未开通时提交返回 ModelNotOpen(404)，
#   且 /models 列表**不区分**已开通/未开通（130 个模型里多数只是可见），
#   只能以实际提交结果为准。2026-08 实测本账号下以下两个 model_id 可成功创建任务：
#     - doubao-seedance-1-0-pro-fast-251015  （1.0 系列快速版）
#     - doubao-seedance-1-0-pro-250528       （1.0 系列标准版）
#   其余（wan2-* / 2.0-* / 1.0-lite-*）均 ModelNotOpen 或 Shutdown。
#   抽象名固定指向这两个真实 ID，避免误选到未开通模型报 404。
_VIDEO_MODEL_ALIAS = {
    "seedance-2.0-pro": "doubao-seedance-1-0-pro-250528",
    "seedance-2.0-mini": "doubao-seedance-1-0-pro-fast-251015",
}




def get_video_online_config():
    """从 settings 读取视频在线配置。

    视频设置页已迁移为 onlineProviders 列表（第一项为「主账号」），
    后端生成时应优先读取 onlineProviders[0] 的 key/地址，未配置时回退到
    旧版 video.online 字段，保证向后兼容。
    """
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
                video = val.get("video", {}) if isinstance(val, dict) else {}
                online = video.get("online", {}) if isinstance(video, dict) else {}
                providers = video.get("onlineProviders", []) if isinstance(video, dict) else []
                # 优先使用 onlineProviders[0]（主账号）
                if isinstance(providers, list) and providers:
                    vp = providers[0]
                    if isinstance(vp, dict) and (vp.get("apiKey") or vp.get("api_key")):
                        return {
                            "provider": (vp.get("provider") or online.get("provider", "")).strip(),
                            "baseUrl": (vp.get("baseUrl") or vp.get("apiBase") or online.get("baseUrl", "")).strip(),
                            "apiKey": (vp.get("apiKey") or vp.get("api_key") or "").strip(),
                            "model": (online.get("model") or "").strip(),
                        }
                return {
                    "provider": (online.get("provider") or "").strip(),
                    "baseUrl": (online.get("baseUrl") or online.get("apiBase") or "").strip(),
                    "apiKey": (online.get("apiKey") or online.get("api_key") or "").strip(),
                    "model": (online.get("model") or "").strip(),
                }
        finally:
            conn.close()
    except Exception:
        pass
    return {"provider": "", "baseUrl": "", "apiKey": "", "model": ""}


def is_online_engine(params):
    """生成参数是否显式要求在线视频引擎。"""
    return (params or {}).get("engine") == "online"


def is_online_model(model_id):
    """model_id 是否命中已知在线视频模型名（seedance/kling/vidu 等）。"""
    m = (model_id or "").lower()
    return any(marker in m for marker in ONLINE_VIDEO_MODEL_MARKERS)


def resolve_engine(params):
    """判定本次生成用在线还是本地引擎。

    规则（显式 engine 优先，缺省保守回退本地）：
      - engine == 'online' -> 在线（要求已配置 video.online，否则诚实报错）
      - engine == 'local'  -> 本地 ComfyUI
      - engine == 'auto'   -> model_id 命中在线模型名 -> 在线；否则本地
      - 缺省（None/''）     -> 本地（保持历史行为：MODEL_OPTIONS 云端命名在本地被 ComfyUI 等价替代）
    """
    engine = (params or {}).get("engine")
    if engine == "online":
        return "online"
    if engine == "local":
        return "local"
    if engine == "auto":
        return "online" if is_online_model((params or {}).get("model_id")) else "local"
    return "local"


# 视频模型（Seedance/Kling/Vidu 等）会**字面渲染**文学比喻：分镜写「红圈像一只眼睛」，
# 模型会在日历上画出一只真实眼睛；写「嘴挂闹钟」会画出一张嘴叼着闹钟。下述清洗在组装
# 视频 prompt 时剥离「像/如/似[人体器官]」类比喻，避免非人物物体被渲染出真实人体器官
# （眼/嘴/脸/手），这是「物体上长眼睛/嘴巴」类怪象的根因（与首帧注入无关）。
_BODY_PART_WORDS = ("眼睛", "耳朵", "鼻子", "嘴", "脸", "手", "手指", "舌头",
                   "牙齿", "嘴唇", "睫毛", "眉毛", "眼")
_SIMILE_RE = re.compile(
    r"(像|如|似|仿佛|宛若|好似|犹如|如同|如\w*一般|跟\w*一样)\s*"
    r"(一?[只个双对]{0,2}\s*)?"
    r"(" + "|".join(_BODY_PART_WORDS) + r")"
    r"[^，。；、]{0,6}"
)
_REVERSE_OBJECT_BODY = (
    "；反向约束：禁止在日历、挂历、闹钟、物品等非人物物体上渲染真实人体器官"
    "（眼睛、嘴、脸、手），保持物体原本外观，不得出现肉体或器官附着在物件上"
)


def _sanitize_body_part_metaphor(text):
    """剥离画面描述里的「像[人体器官]」比喻，返回 (清洗后文本, 是否修改)。

    仅当存在比喻词（像/如/似…）+ 人体器官时才删除该比喻片段，保留其余主体描述，
    避免误伤正常无比喻的文案（如「她的眼睛红了」不含比喻词，不会误删）。
    """
    if not text:
        return text, False
    new = _SIMILE_RE.sub("", text)
    if new == text:
        return text, False
    # 比喻删除后清理残留孤立主语（如「红圈」）与多余标点
    new = re.sub(r"[，；;,、]+\s*$", "", new).strip()
    new = re.sub(r"\s*，\s*，+", "，", new)
    new = re.sub(r"^[\s，；;,、]+", "", new).strip()
    return new, True


def _plain_prompt(segment, shots):
    """在线视频模型（Seedance/Kling/Vidu 等）对中文描述支持良好，直接用中文分镜文本作 prompt。

    此前只取 s.get("description") 一项拼接，导致景别/机位/运镜/焦段/动作/镜头设定/画外音/对白
    /反向提示词/时长等结构化字段全部丢失 —— 模型只能靠 description 一长串自然语言去猜景别与运镜，
    极易出现「画面描述写了固定机位，生成出来却随意推拉」之类的不受控结果。

    现按分镜卡片逐镜用语义标签【画面描述/画外音/对白/景别/机位/运镜/焦段/动作/镜头设定/反向提示词/时长】
    分行注入，让模型对每个维度独立识别。P3 卡片已补全的字段（fix-id 66399302 后落库齐全）会被
    自动读出；缺字段直接跳过不占位。
    """
    blocks = []
    _metaphor_hit = False
    scene = (segment or {}).get("scene_description")
    if scene:
        blocks.append("【场景总纲】" + str(scene).strip())

    for idx, s in enumerate((shots or [])[:6], 1):
        # 字段顺序按模型关注度：先画面/对白（叙事），再技术参数（控制），最后反向（禁区）
        fields = []
        d, _hit = _sanitize_body_part_metaphor((s.get("description") or "").strip())
        if _hit:
            _metaphor_hit = True
        if d:
            fields.append("画面描述：" + d)
        vo = (s.get("voiceover") or "").strip()
        if vo:
            fields.append("画外音：" + vo)
        dia = (s.get("dialogue") or "").strip()
        if dia:
            fields.append("对白：" + dia)
        act = (s.get("action_text") or s.get("action") or "").strip()
        if act:
            fields.append("动作：" + act)
        st = (s.get("shot_type") or "").strip()
        if st:
            fields.append("景别：" + st)
        ca = (s.get("camera_angle") or "").strip()
        if ca:
            fields.append("机位：" + ca)
        cm = (s.get("camera_movement") or "").strip()
        if cm:
            fields.append("运镜：" + cm)
        fl = (s.get("focal_length") or "").strip()
        if fl:
            fields.append("焦段：" + fl)
        sett = (s.get("setting") or "").strip()
        if sett:
            fields.append("镜头设定：" + sett)
        np = (s.get("negative_prompt") or "").strip()
        if np:
            fields.append("反向提示词：" + np)
        dur = s.get("duration")
        try:
            if dur is not None and int(dur) > 0:
                fields.append("时长：%d秒" % int(dur))
        except Exception:
            pass
        if len(fields) > 0:
            blocks.append("【分镜 %d】\n%s" % (idx, "\n".join(fields)))

    if not blocks:
        return (scene or "AI 短剧片段").strip()[:2400]

    prompt = "\n\n".join(blocks)
    # 清理分镜卡片里的 @[角色名]/@角色名 胶囊占位符：方舟是中文视频模型，不认 @[程晴] 这种
    # 前端占位语法，必须还原成「程晴」模型才能正确识别角色，否则会困惑或忽略。
    import re as _re
    prompt = _re.sub(r'@\[([^\]]+)\]', r'\1', prompt)          # @[程晴] -> 程晴
    prompt = _re.sub(r'@([\w\u4e00-\u9fff]+)', r'\1', prompt)  # 兜底 @程晴 -> 程晴
    # 在线视频模型对长 prompt 容忍度更高（Seedance 实际可吃 2k+），放宽到 2400 以保留结构
    if len(prompt) > 2400:
        prompt = prompt[:2400]
        logger.warning("[online_video] prompt 超 2400 字已截断，可能丢失末镜字段（考虑缩短画面描述）")
    if _metaphor_hit:
        # 分镜文案出现「像[人体器官]」比喻（如「红圈像一只眼睛」），比喻文本已剥离，
        # 仍追加反向约束兜底：明确禁止视频模型在物体上渲染真实人体器官。
        prompt += _REVERSE_OBJECT_BODY
    return prompt


def _submit_url_for(provider, base_url):
    """按平台返回视频任务提交端点（对齐 online_img_gen 按 provider 选 endpoint 的思路）。"""
    b = (base_url or "").strip().rstrip("/")
    if not b:
        return ""
    low = b.lower()
    if provider == "volcano":
        # 火山方舟异步任务端点；baseUrl 填到 /api/v3 或完整端点均可
        if low.endswith("/contents/generations/tasks"):
            return b
        return b + "/contents/generations/tasks"
    # 通用 OpenAI 兼容：以已知视频端点后缀结尾则直接使用，否则视作 base 拼接 /video/submissions
    if low.endswith("/video/submissions") or low.endswith("/video/generations") or low.endswith("/videos"):
        return b
    return b + "/video/submissions"


def _resolve_submit_url(base_url):
    """通用 OpenAI 兼容提交端点归一化（保留给非火山平台 / 历史调用）。"""
    return _submit_url_for("", base_url) or _submit_url_for("openai", base_url)


def _collect_asset_images(asset_refs):
    """从片段资产引用取出可用的角色 / 场景参考图本地路径。

    优先级（与本地 ComfyUI 注入 + 在线方舟 image_url 输入语义对齐）：
      1) asset_reference_set.image_url（角色肖像图主存处，含 standard_portrait / front / full_body）
      2) assets.asset_path（主图）
      3) assets.cover_path（封面图）
    读不到返回 None，由调用方诚实降级。
    """
    try:
        from features.reference_set import resolve_ref_local_path
    except Exception:
        resolve_ref_local_path = None

    role_path = None
    scene_path = None
    prop_path = None
    for a in (asset_refs or []):
        aid = a.get("asset_id")
        if not aid:
            continue
        row = None
        try:
            import db as _db
            conn = _db.get_conn()
            try:
                row = _db.fetch_one(
                    conn, "SELECT type, asset_path, cover_path FROM assets WHERE asset_id=?", (aid,))
            finally:
                conn.close()
        except Exception as e:
            logger.warning("[online_video] 资产读取失败（跳过该引用）: %s", e)
        if not row:
            continue
        atype = row.get("type")
        main_path = row.get("asset_path") or row.get("cover_path")
        chosen = None
        if atype in ("role", "scene") and resolve_ref_local_path:
            ref_p = _resolve_ref_image(aid, resolve_ref_local_path)
            if ref_p and os.path.isfile(ref_p):
                chosen = ref_p
        if not chosen and main_path and os.path.isfile(main_path):
            chosen = main_path
        if not chosen:
            continue
        if atype == "role" and role_path is None:
            role_path = chosen
        elif atype == "scene" and scene_path is None:
            scene_path = chosen
        elif atype == "prop" and prop_path is None:
            prop_path = chosen
    return role_path, scene_path, prop_path


def _resolve_ref_image(asset_id, resolve_fn):
    """从 asset_reference_set 取该资产的首张可用参考图本地路径。

    优先级 ref_kind: standard_portrait > front > 任意 ref_kind。
    找不到返回 None。resolve_fn 是 features.reference_set.resolve_ref_local_path。
    """
    try:
        import db as _db
        conn = _db.get_conn()
        try:
            for kind in ("standard_portrait", "front"):
                row = _db.fetch_one(
                    conn,
                    "SELECT image_url FROM asset_reference_set "
                    "WHERE asset_id=? AND ref_kind=? "
                    "ORDER BY created_at DESC LIMIT 1",
                    (asset_id, kind),
                )
                if row and row.get("image_url"):
                    p = resolve_fn(row["image_url"])
                    if p and os.path.isfile(p):
                        return p
            # 兜底：任意 ref_kind 取最新的 1 张
            row = _db.fetch_one(
                conn,
                "SELECT image_url FROM asset_reference_set "
                "WHERE asset_id=? ORDER BY created_at DESC LIMIT 1",
                (asset_id,),
            )
            if row and row.get("image_url"):
                return resolve_fn(row["image_url"])
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[online_video] 参考图查找失败 (asset=%s): %s", asset_id, e)
    return None


# 开镜头主体判定：无人物 / 插入 / 空镜 / 道具特写等镜头不应注入角色肖像首帧，
# 否则在线视频模型会把「角色脸」与「道具特写」文本融合，把物体渲染到人脸上
# （典型事故：男主嘴巴挂闹钟）。
_CHARACTERLESS_SHOT_TYPES = {
    "insert", "cutaway", "empty", "bk", "montage", "prop", "object", "detail",
}
# 常见无生命物体名词（出现在开镜头文本中即认为该镜头主体是物体而非人脸），
# 用于拦截「角色肖像被强塞进道具特写」导致的物体-人脸融合事故。
_OBJECT_CUES = {
    "闹钟", "手机", "杯子", "杯", "书本", "书", "钥匙", "门", "窗", "车", "灯", "桌子",
    "桌", "椅", "钟", "表", "电脑", "镜子", "照片", "信", "花", "碗", "盘", "笔", "包",
    "伞", "鞋", "衣服", "床", "墙", "树", "云", "海", "山", "太阳", "月亮", "星", "街",
    "房", "楼", "桥", "路", "旗", "幕", "屏", "画", "雕像", "墓", "碑", "箱", "柜",
    "瓶", "罐", "盒", "本子", "眼镜", "帽子", "钟楼", "路灯", "烟花", "蛋糕", "礼物",
    "手机", "相机", "电视", "音箱", "玩具", "乐器", "吉他", "琴", "球", "地图", "日历",
}


def _first_shot(shots):
    """取开镜头（列表已按 index 升序，第一个即视频开头）。"""
    if not shots:
        return None
    return shots[0]


def _opening_text(shot):
    """聚合开镜头的文本，用于判定主体是人物还是物体。"""
    if not shot:
        return ""
    parts = [
        shot.get("description") or "",
        shot.get("image_prompt") or "",
        shot.get("action_text") or "",
        shot.get("dialogue") or "",
        shot.get("setting") or "",
    ]
    return " ".join(p for p in parts)


def _opening_has_object(text):
    if not text:
        return False
    return any(cue in text for cue in _OBJECT_CUES)


def _parse_shot_asset_refs(shot):
    """解析单个 shot 的 asset_refs（可能是 JSON 字符串或列表），归一为
    [{'asset_id', 'asset_type'}]；无则返回 None。"""
    if not shot:
        return None
    raw = shot.get("asset_refs")
    if not raw:
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return None
    if not isinstance(raw, list):
        return None
    out = []
    for a in raw:
        if isinstance(a, dict) and a.get("asset_id"):
            out.append({
                "asset_id": a.get("asset_id"),
                "asset_type": a.get("asset_type") or a.get("type"),
            })
    return out or None


def _asset_names(asset_ids):
    """按 asset_id 批量查资产名（用于判定开镜头文本是否提及该角色）。"""
    ids = [i for i in (asset_ids or []) if i]
    if not ids:
        return []
    try:
        import db as _db
        conn = _db.get_conn()
        try:
            rows = _db.fetch_all(
                conn,
                "SELECT asset_id,name FROM assets WHERE asset_id IN (%s)"
                % ",".join("?" * len(ids)),
                ids,
            )
            return [r.get("name") for r in rows if r.get("name")]
        finally:
            conn.close()
    except Exception:
        return []


def _resolve_first_frame(asset_refs, params=None, shots=None):
    """挑选注入在线视频的首帧参考图，返回 (本地路径, 来源, 说明) 或 (None, None, 说明)。

    优先级（彻底修复「物体渲染到人脸」）：
      1) params.first_frame（前序尾帧，最贴合镜头连续性）
      2) 开镜头实际主体的参考图：
         - 角色肖像，仅当开镜头文本确实以该角色为主体（提及角色名/男主/女主，
           且不是无人物/插入/道具特写镜头）时才注入；
         - 否则若开镜头绑定/提及道具 → 道具参考图（对象正确呈现）；
         - 否则若绑定/提及场景 → 场景参考图；
         - 否则纯文本生成（绝不强行注入人脸，避免模型把物体画到人脸上）。
      3) 退化：segment 级聚合资产（角色 > 道具 > 场景）。
    """
    params = params or {}
    p = params.get("first_frame")
    if p and os.path.isfile(p):
        return p, "first_frame", "注入前序尾帧作为首帧"

    role_path, scene_path, prop_path = _collect_asset_images(asset_refs)
    note = ""

    # 开镜头感知：首帧必须匹配视频开头的真实主体
    opening = _first_shot(shots)
    if opening is not None:
        otext = _opening_text(opening)
        # 开镜头自身绑定的资产优先于 segment 级聚合
        orefs = _parse_shot_asset_refs(opening)
        if orefs:
            orp, osc, op_ = _collect_asset_images(orefs)
            role_path = orp or role_path
            scene_path = osc or scene_path
            prop_path = op_ or prop_path
        role_ids = [
            a.get("asset_id") for a in (orefs or asset_refs or [])
            if (a.get("asset_type") or a.get("type")) == "role"
        ]
        role_names = _asset_names(role_ids)
        role_mentioned = any(n and n in otext for n in role_names) or (
            "男主" in otext or "女主" in otext or "主角" in otext
        )
        has_object = _opening_has_object(otext)
        characterless = (opening.get("shot_type") or "") in _CHARACTERLESS_SHOT_TYPES or (
            "无人物" in otext or "空镜" in otext or "纯道具" in otext
        )
        # 角色不是开镜头主体（文本未提及角色，且开镜头是无人物/物体镜头）
        # → 不注入角色肖像，避免模型把物体渲染到人脸上。
        if role_path and not (role_mentioned or (not characterless and not has_object)):
            role_path = None
            note = ("开镜头主体为物体/无人物镜头，跳过角色肖像首帧"
                    "（避免模型把物体渲染到人脸上，如「嘴挂闹钟」）")

    if role_path:
        return role_path, "role", note or "注入角色肖像首帧"
    if prop_path:
        return prop_path, "prop", note or "注入道具参考图首帧"
    if scene_path:
        return scene_path, "scene", note or "注入场景参考图首帧"
    return None, None, note or "无可用首帧参考图，按纯文本生成"


def _image_data_uri(path, max_bytes=8 * 1024 * 1024):
    """本地图片转 base64 data URI。

    火山方舟接受 data URI 作为图生视频首帧输入（2026-08-29 实测返回 cgt-* 任务 id），
    因此本地资产无需先传图床即可注入。超过 max_bytes 返回 None（避免超大请求体）。
    """
    try:
        if os.path.getsize(path) > max_bytes:
            logger.warning("[online_video] 参考图超过 %s 字节，跳过注入: %s" % (max_bytes, path))
            return None
        ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                "png": "image/png", "webp": "image/webp"}.get(ext, "image/png")
        with open(path, "rb") as f:
            return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode("ascii"))
    except Exception as e:
        logger.warning("[online_video] 参考图编码失败（降级为纯文本）: %s", e)
        return None


def _build_volcano_payload(model, prompt, size, duration, seed, ratio=None,
                           generate_audio=False, image_path=None):
    """火山方舟 Seedance 文生视频请求体（content 数组 + 顶层生成参数）。

    ratio / generate_audio 取前端用户选择（worker 透传 params.ratio / params.audio）：
    此前二者被硬编码为 "16:9"/False，用户改了比例、勾了「生成音频」也不生效。
    """
    # size 形如 "1280x720" -> 分辨率档位
    resolution = "720p"
    if size in ("854x480", "640x360"):
        resolution = "480p"
    elif size in ("1920x1080",):
        resolution = "1080p"
    dur = max(2, min(int(duration or 5), 12))  # Seedance 支持 2~12s
    # 资产注入（图生视频首帧）：在线分支此前完全丢弃 asset_refs、只按文本生成，
    # 导致「生成的视频与上传资产无关」（本地分支有 IP-Adapter / ControlNet 注入）。
    content = [{"type": "text", "text": prompt}]
    data_uri = _image_data_uri(image_path) if image_path else None
    if data_uri:
        content.append({"type": "image_url", "image_url": {"url": data_uri}})
    body = {
        "model": model,
        "content": content,
        "duration": dur,
        "ratio": ratio or "16:9",
        "resolution": resolution,
        "watermark": False,
        "generate_audio": bool(generate_audio),
    }
    if seed:
        body["seed"] = int(seed)
    return body


def _safe_body(data, limit=4000):
    """请求体/响应体安全转字符串（data 可能是 bytes）。"""
    try:
        if isinstance(data, bytes):
            return data.decode("utf-8", "ignore")[:limit]
        return str(data)[:limit]
    except Exception:
        return ""


def _http_json(method, url, payload=None, timeout=60, headers=None, retries=3):
    """urllib JSON 请求（带指数退避，4xx 不重试）。

    统一留痕（铁律：所有调用模型的操作必须打印详细日志）：
    视频生成（火山 Seedance / 混元等）所有调用都经过本函数，
    在此统一记录请求体、响应体、耗时与失败原因，一次覆盖全部调用点。
    """
    last_err = None
    _t0 = time.time()
    for i in range(retries):
        try:
            body = None
            if payload is not None:
                body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(url, data=body, method=method)
            req.add_header("Content-Type", "application/json")
            req.add_header("User-Agent", "manju-agent/1.0")
            for k, v in (headers or {}).items():
                req.add_header(k, v)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8") or "{}"
            logger.info(json.dumps({
                "event": "online_video_http_ok",
                "method": method, "url": url, "attempt": i + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "request": _safe_body(body) if body is not None else "",
                "response": raw[:4000],
            }, ensure_ascii=False))
            return json.loads(raw)
        except urllib.error.HTTPError as e:
            logger.error(json.dumps({
                "event": "online_video_http_error",
                "method": method, "url": url, "attempt": i + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "http_code": getattr(e, "code", None),
                "error": _http_err_body(e),
                "request": _safe_body(body) if body is not None else "",
            }, ensure_ascii=False))
            if e.code < 500:
                raise
            last_err = e
        except Exception as e:
            logger.error(json.dumps({
                "event": "online_video_http_error",
                "method": method, "url": url, "attempt": i + 1,
                "duration_ms": int((time.time() - _t0) * 1000),
                "exc_type": type(e).__name__,
                "error": str(e)[:800],
                "request": _safe_body(body) if body is not None else "",
            }, ensure_ascii=False))
            last_err = e
        if i < retries - 1:
            time.sleep(1 + i * 2)
    raise last_err


def _http_err_body(e):
    try:
        return (e.read() or b"").decode("utf-8")[:300]
    except Exception:
        return str(e)


def _download(url, dest, timeout=180):
    req = urllib.request.Request(url, headers={"User-Agent": "manju-agent/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
    return dest


def _extract_task_id(resp):
    if not isinstance(resp, dict):
        return None
    for k in ("id", "task_id", "job_id", "request_id"):
        v = resp.get(k)
        if isinstance(v, str) and v:
            return v
    data = resp.get("data")
    if isinstance(data, dict):
        for k in ("id", "task_id", "job_id"):
            v = data.get(k)
            if isinstance(v, str) and v:
                return v
    return None


def _extract_status(resp):
    if not isinstance(resp, dict):
        return ""
    for k in ("status", "task_status", "state"):
        v = resp.get(k)
        if isinstance(v, str) and v:
            return v
    output = resp.get("output") or {}
    if isinstance(output, dict) and isinstance(output.get("status"), str):
        return output["status"]
    data = resp.get("data")
    if isinstance(data, dict):
        for k in ("status", "task_status"):
            if isinstance(data.get(k), str):
                return data[k]
    return ""


def _extract_media_url(resp):
    if not isinstance(resp, dict):
        return None
    # 火山方舟：content.video_url（可能为字符串或 {"url": ...}）
    content = resp.get("content")
    if isinstance(content, dict):
        v = content.get("video_url")
        if isinstance(v, str) and v:
            return v
        if isinstance(v, dict) and isinstance(v.get("url"), str) and v["url"]:
            return v["url"]
    out = resp.get("output") or {}
    if isinstance(out, dict):
        for k in ("video_url", "url", "video", "result"):
            if isinstance(out.get(k), str) and out[k]:
                return out[k]
    res = resp.get("results")
    if isinstance(res, dict):
        v = res.get("url") or res.get("video_url") or res.get("video")
        if isinstance(v, str) and v:
            return v
    if isinstance(res, list) and res:
        for item in res:
            if isinstance(item, dict):
                v = item.get("url") or item.get("video_url")
                if isinstance(v, str) and v:
                    return v
    data = resp.get("data")
    if isinstance(data, dict):
        v = data.get("url") or data.get("video_url")
        if isinstance(v, str) and v:
            return v
    if isinstance(data, list) and data:
        for item in data:
            if isinstance(item, dict):
                v = item.get("url") or item.get("video_url")
                if isinstance(v, str) and v:
                    return v
    return None


def generate_segment_video_online(segment, shots, asset_refs, out_path, params=None, emitter=None):
    """在线视频模型生成单个分镜视频。返回 (level, note, tail_frame)。"""
    cfg = get_video_online_config()
    params = params or {}

    def _log(msg):
        logger.info("[online_video] %s" % msg)
        if emitter is not None:
            emitter.log(msg)

    # 诚实校验：缺配置直接 fail，绝不静默回退本地
    missing = [n for n in ("baseUrl", "apiKey") if not cfg.get(n)]
    model = (params.get("model_id") or cfg.get("model") or "").strip()
    if missing or not model:
        return ("fail",
                "在线视频模型未配置完整（缺少 %s；model=%r）。请到「设置 → 模型配置 → 视频」填写在线视频 API（baseUrl/apiKey/model），或把生成引擎切回「本地」。"
                % (", ".join(missing) if missing else "无", model),
                None)

    # 云端命名（seedance-2.0-pro/mini）→ 火山真实模型 ID；已是真实 ID 则原样返回
    model = _VIDEO_MODEL_ALIAS.get(model.lower(), model)

    resolution = params.get("resolution") or (segment or {}).get("resolution") or "720p"
    size = _RESOLUTION_SIZE.get(resolution, "1280x720")
    duration = int(params.get("duration") or 5)
    seed = params.get("seed") or 0

    provider = (cfg.get("provider") or "").strip().lower()
    # 兜底：provider 未填但 baseUrl 明显是火山方舟域名时按火山协议处理
    if not provider and "volces.com" in (cfg.get("baseUrl") or "").lower():
        provider = "volcano"

    prompt = _plain_prompt(segment, shots)
    # 结构化日志：方便在 manju_backend.log 用 grep "[online_video] prompt built" 校验模型实际收到什么
    _log("prompt built chars=%d preview=%s" % (len(prompt), prompt[:160].replace("\n", " ⏎ ")))
    submit_url = _submit_url_for(provider, cfg["baseUrl"])
    headers = {"Authorization": "Bearer %s" % cfg["apiKey"]}

    if emitter is not None:
        emitter.step_by_name("组装 workflow",
                             log="在线视频模型 %s（火山Seedance 异步任务准备）" % model
                                 if provider == "volcano" else
                             "在线视频模型 %s（异步任务准备）" % model)

    # 资产注入：本函数此前收了 asset_refs 却从未使用，在线生成完全按文本走，
    # 于是「生成的视频与上传的资产无关」。与本地 ComfyUI 分支对齐：
    # 优先前序尾帧（镜头连续性）→ 角色资产图（人物一致）→ 场景资产图（场景一致）。
    image_path, img_src, ff_note = _resolve_first_frame(asset_refs, params, shots=shots)
    if image_path:
        _log("注入资产参考图（来源=%s）：%s" % (img_src, os.path.basename(image_path)))
    elif asset_refs:
        _log("%s（仍按纯文本生成）" % (ff_note or "有 %d 条资产引用但未取到可用图片" % len(asset_refs)))

    if provider == "volcano":
        payload = _build_volcano_payload(model, prompt, size, duration, seed,
                                         ratio=params.get("ratio"),
                                         generate_audio=params.get("audio"),
                                         image_path=image_path)
    else:
        payload = {"model": model, "prompt": prompt, "size": size, "duration": duration}
        if seed:
            payload["seed"] = int(seed)

    _log("提交在线视频任务：model=%s size=%s duration=%ss" % (model, size, duration))
    try:
        submit_resp = _http_json("POST", submit_url, payload=payload, timeout=60, headers=headers)
    except urllib.error.HTTPError as e:
        # HTTPError 的 body 是一次性 stream：read 一次后再读即空串。
        # 旧实现先 _log 读一次、再拼错误消息读一次，导致用户只看到
        # 「在线视频提交失败（HTTP 404）：」而看不到方舟给的真实原因。
        body = _http_err_body(e)
        _log("提交失败（HTTP %s）%s" % (e.code, body))
        note = "在线视频提交失败（HTTP %s）：%s" % (e.code, body)
        if "ModelNotOpen" in (body or ""):
            note += "；该模型未开通（ModelNotOpen）：请到火山方舟控制台开通后重试，或改选列表中已开通的模型"
        elif "InvalidEndpointOrModel" in (body or ""):
            note += "；模型名不存在或账号无权限，请核对模型 ID 是否已开通"
        return "fail", note, None
    except Exception as e:
        _log("提交失败：%s" % e)
        return "fail", "在线视频提交失败：%s" % e, None

    task_id = _extract_task_id(submit_resp)
    if not task_id:
        return "fail", "在线视频提交响应缺少任务 ID：%s" % str(submit_resp)[:200], None

    if emitter is not None:
        emitter.step(1, "提交在线视频任务", model=model,
                     log="任务已提交 #%s（实际模型：%s）" % (task_id, model))

        poll_url = "%s/%s" % (submit_url.rstrip("/"), task_id)
        poll_timeout = int(params.get("video_poll_timeout") or 600)
        poll_interval = int(params.get("video_poll_interval") or 8)
        deadline = time.time() + poll_timeout

        if emitter is not None:
            emitter.step(2, "在线生成中", model=model,
                         log="等待在线模型生成视频（最长 %ss，约每 %ss 轮询一次；model=%s）"
                             % (poll_timeout, poll_interval, model))

    while time.time() < deadline:
        try:
            q = _http_json("GET", poll_url, timeout=30, headers=headers)
        except Exception as e:
            _log("轮询失败（稍后重试）：%s" % e)
            time.sleep(poll_interval)
            continue
        st = _extract_status(q).lower()
        if st in _FAILED_STATES:
            return "fail", "在线视频任务失败：%s" % str(q)[:200], None
        if st in _DONE_STATES:
            media_url = _extract_media_url(q)
            if not media_url:
                return "fail", "在线视频任务成功但缺少可下载结果：%s" % str(q)[:200], None
            _log("下载在线视频：%s" % media_url[:120])
            try:
                _download(media_url, out_path)
            except Exception as e:
                return "fail", "在线视频下载失败：%s" % e, None
            _log("在线视频已保存：%s" % out_path)
            if emitter is not None:
                emitter.log("在线视频生成完成：%s" % out_path)
            return "full", "在线视频生成完成（%s）" % model, None
        time.sleep(poll_interval)

    return "fail", "在线视频生成超时（%ss 未返回结果）" % poll_timeout, None


def get_online_video_models(provider, api_base, api_key):
    """获取在线视频平台可用模型列表（对齐 get_online_img_models）。

    优先尝试平台 /models 接口，失败或未配置时返回兜底推荐列表。
    返回：{ "models": [...], "source": "remote"|"fallback", "note": str|None }
    """
    api_base = (api_base or "").strip().rstrip("/")
    api_key = (api_key or "").strip()
    fallback = list(_ONLINE_VIDEO_MODEL_FALLBACKS.get(provider, []))

    if not api_base or not api_key:
        return {"models": fallback, "source": "fallback", "note": "请填写 API 地址与 Key 后刷新"}

    url = ""
    try:
        headers = {"Authorization": "Bearer " + api_key}
        if provider == "volcano":
            # 用户可能把完整任务端点填在 API 地址里，回退到 /api/v3 前缀再拼 /models
            base = api_base.rstrip("/")
            for suffix in ("/contents/generations/tasks", "/contents/generations"):
                if base.endswith(suffix):
                    base = base[: -len(suffix)]
                    break
            url = base + "/models"
            raw = _http_json("GET", url, timeout=20, headers=headers)
            # _http_json 内部已 return json.loads(...)（dict），此处再 json.loads(dict)
            # 会抛 "the JSON object must be str, bytes or bytearray, not dict"，
            # 导致模型列表永远拉取失败、只能退回硬编码兜底（用户会选到账号未开通的模型）。
            data = raw if isinstance(raw, dict) else json.loads(raw)
            items = [(m.get("id"), m.get("status") or "") for m in data.get("data", []) if m.get("id")]
            # 保留 Shutdown（硬下架）过滤；**不再过滤 Retiring**——用户要求下拉里
            # 完整展示方舟 /models 视频家族全集（包括 Retiring 中的 lite-t2v/lite-i2v-250428），
            # 是否可调用以 API 实际返回为准，404 时前端会显示明确错误（不让用户被"隐藏选项"反复困惑）。
            items = [(mid, st) for mid, st in items if st != "Shutdown"]
            # 优先保留方舟的「视频」家族（seedance / kling / jimeng / vidu / wanx / wan / cogvideo / sora 等），
            # 避免混入大量文本/图像/embedding 模型让下拉框失控；
            # 同时支持 wan2-* 等新系列（marker 列表里加过 "wan"）。
            video_markers = ("seedance", "kling", "jimeng", "vidu", "cogvideo", "cogvideox",
                             "wanx", "wan", "hunyuan-video", "sora", "minimax", "pika",
                             "runway", "genmo", "ltx", "veo")
            vid = [(mid, st) for mid, st in items
                   if any(mk in mid.lower() for mk in video_markers)]
            if vid:
                items = vid
            elif not items:
                return {"models": fallback, "source": "fallback",
                        "note": "平台返回的模型列表为空或全部已下架"}
            # 直接返回方舟 /models 拉到的「视频家族」模型（已过滤 Shutdown 硬下架）。
            # 不做白名单裁剪：用户要的是方舟返回的完整视频模型列表。
            # 额外回传 statuses 映射（新增字段，不改动 models 结构 → 老前端向后兼容）：
            # 前端据此给 Retiring 模型打「可能 404」标记，避免用户反复选中注定失败的
            # lite-i2v/lite-t2v（2026-08-31 实测这两个在你账号下提交必 404）。
            return {
                "models": [mid for mid, _ in items],
                "statuses": {mid: (st or "Active") for mid, st in items},
                "source": "remote",
                "note": None,
            }
        # 通用 OpenAI 兼容视频平台暂无公开列表接口，直接返回兜底
        return {"models": fallback, "source": "fallback", "note": "该平台暂不支持自动拉取模型列表"}
    except Exception as e:
        logger.warning("get_online_video_models failed provider=%s url=%s err=%s", provider, url, e)
        # 火山 provider 失败兜底：用本账号实测可调用白名单（不要回到老 fallback，
        # 那个列表里大量是未开通/已下架模型，对你来说会全部 404）
        if provider == "volcano":
            return {"models": fallback, "source": "fallback", "note": str(e)[:300]}
        return {"models": fallback, "source": "fallback", "note": str(e)[:300]}


def aggregate_video_models(providers):
    """聚合多个在线视频账号（链接 + Key）的模型列表，合并去重并标注来源。

    providers: [ { name?, provider, baseUrl?, apiKey }, ... ]
    返回: { "models": [ {id, source} ], "source": "remote"|"fallback", "note": str|None }
    - 多账号模型合并去重；重复 model 的 source 用 "/" 拼接（如 "火山主号/火山备用"）。
    - 缺 provider / baseUrl / apiKey 的条目自动跳过；单个账号拉取失败不影响其他账号。
    - source 为空字符时仅用于去重，不污染 source 标签。
    """
    merged = {}
    statuses = {}   # model_id -> 方舟状态（Active / Retiring / …），供前端标注可用性
    notes = []
    for p in (providers or []):
        if not isinstance(p, dict):
            continue
        provider = (p.get("provider") or "").strip()
        base = (p.get("baseUrl") or p.get("apiBase") or "").strip()
        key = (p.get("apiKey") or p.get("api_key") or "").strip()
        name = (p.get("name") or provider or "").strip()
        if not provider or not base or not key:
            continue
        try:
            r = get_online_video_models(provider, base, key)
            for m in (r.get("models") or []):
                if isinstance(m, str) and m:
                    if m not in merged:
                        merged[m] = {"id": m, "source": name}
                    else:
                        src = merged[m]["source"]
                        if name and name not in src.split("/"):
                            merged[m]["source"] = src + "/" + name
            # 合并各账号回传的状态：任一方标记为 Retiring 就以 Retiring 为准（保守）
            for mid, st in (r.get("statuses") or {}).items():
                if mid in merged:
                    if st and st != "Active":
                        statuses[mid] = st
                    else:
                        statuses.setdefault(mid, st or "Active")
            if r.get("note"):
                notes.append("%s: %s" % (name or provider, r.get("note")))
        except Exception as e:
            notes.append("%s: 拉取失败 %s" % (name or provider, str(e)[:200]))
    models = list(merged.values())
    return {
        "models": models,
        "statuses": statuses,
        "source": "remote" if models else "fallback",
        "note": "; ".join(notes) if notes else None,
    }