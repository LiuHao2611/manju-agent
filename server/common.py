# -*- coding: utf-8 -*-
"""统一响应信封与错误码（AGENT_GUIDE §5 / SCHEMA_INDEX §7）。

所有接口返回：{ code, data, message, timestamp }
code = 0 表示成功；非 0 为错误码（见 ERROR_CODES）。
"""
import time
import uuid
import os
import logging


# 统一日志目录：默认项目内 logs/（跨机器安全，不再写死 D:\AI\logs）。
# 允许通过 MANJU_LOG_DIR 覆盖（部署环境无权限 / 默认日志文件被占用时可用）。
_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))           # .../server
REPO_ROOT = os.path.dirname(_SERVER_DIR)                            # 项目根（manju_agent）
LOG_DIR = os.environ.get("MANJU_LOG_DIR") or os.path.join(REPO_ROOT, "logs")


def setup_logging(name="app"):
    """把应用日志同时写到 <项目>/logs/<name>.log 与 stdout（stdout 由启动脚本再重定向到项目内 logs）。

    返回该模块的 logger，供 print 替代使用。幂等：重复调用不会叠加 handler。
    """
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
    except Exception:
        pass
    log_path = os.path.join(LOG_DIR, name + ".log")
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    already = any(
        isinstance(h, logging.FileHandler)
        and getattr(h, "baseFilename", "").replace("\\", "/").endswith(name + ".log")
        for h in root.handlers
    )
    if not already:
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(fh)
        root.addHandler(sh)
        if root.level == logging.NOTSET or root.level > logging.INFO:
            root.setLevel(logging.INFO)
    # 让 uvicorn 的访问/错误日志也落到同一文件体系
    for nm in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        lg = logging.getLogger(nm)
        lg.setLevel(logging.INFO)
        lg.propagate = False
        if not lg.handlers:
            lg.addHandler(fh)
            lg.addHandler(sh)
    return logging.getLogger(name)


def envelope(code=0, data=None, message="ok", request_id=None):
    return {
        "code": code,
        "data": data,
        "message": message,
        "request_id": request_id or uuid.uuid4().hex,
        "timestamp": int(time.time() * 1000),
    }


def paginate(items, total, page, size):
    """KB 列表信封：{items, pagination:{page,page_size,total,total_pages,has_next,has_prev}}"""
    size = size or 1
    page = page or 1
    total_pages = (total + size - 1) // size if size else 0
    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": size,
            "total": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1,
        },
    }


# category{4-digit}: 1xxxx 参数 / 2xxxx 业务 / 3xxxx 鉴权 / 4xxxx 系统 / 5xxxx 第三方
ERROR_CODES = {
    "INVALID_PARAMS":       (10001, 400, "参数格式错误"),
    "MISSING_FIELD":        (10002, 400, "缺少必填字段"),
    "NOT_FOUND":            (40404, 404, "资源不存在"),
    "CONFLICT":             (40909, 409, "资源冲突"),
    "INSUFFICIENT_POINTS":  (20001, 402, "积分不足"),
    "DUPLICATE_REFERENCE":  (20002, 409, "资产引用已存在"),
    "MAX_REFS_EXCEEDED":    (20003, 422, "资产引用超过上限(9)"),
    "DURATION_SUM_MISMATCH":(20004, 422, "分镜时长之和与片段时长不一致"),
    "AUTH_REQUIRED":        (30001, 401, "需要本地鉴权"),
    "INTERNAL_ERROR":       (40001, 500, "系统内部错误"),
    "AI_PROVIDER_TIMEOUT":  (50001, 504, "AI 提供商超时"),
    "AI_CONTENT_BLOCKED":   (50002, 422, "内容被审核拒绝"),
    "AI_QUOTA_EXHAUSTED":   (50003, 429, "AI 上游配额耗尽"),
    "RUNNINGHUB_INVALID_PARAMS": (50004, 400, "工作流参数被拒绝"),

    # ---- 以下为原缺失而静默回落 INTERNAL_ERROR(500) 的错误码：补全以返回正确 HTTP 状态码 ----
    # 说明：ApiError.__init__ 对未登记 name 回退到 (40001, 500)，此前导致大量本应 4xx 的业务错误冒泡成 500。
    "ORB_DISABLED":            (40910, 409, "功能未开启（灰度中）"),
    "NO_STORY":                (20010, 422, "项目中暂无场次/分镜，请提供 story 文本"),
    "BATCH_CREATE_FAILED":     (40011, 500, "批量创建资产失败"),
    "GEN_FAILED":              (40012, 500, "生成失败"),
    "FACE_NO_IMAGE":           (20013, 400, "缺少人脸参考图"),
    "FACE_STORE_FAILED":       (40014, 500, "人脸向量提取成功但落库失败"),
    "ASSET_NOT_FOUND":         (40405, 404, "资产不存在"),
    # 02 资产 v2（SPEC-DEV-002）：40428/40429 原为空号，不与 40430/40431（记忆块/笔记）冲突
    "LOOK_NOT_FOUND":          (40428, 404, "造型不存在"),
    "SUB_ITEM_NOT_FOUND":      (40429, 404, "这个设定项不存在"),
    # C1/C3 场景空间（SPEC-DEV-002）：40428/40429 已用，40433 起
    "LAYOUT_NOT_FOUND":        (40433, 404, "场景布局不存在"),
    "MARK_NOT_FOUND":          (40434, 404, "这个站位标记不存在"),
    "SPOT_NOT_FOUND":          (40435, 404, "这个机位不存在"),
    "IMMUTABLE_MARK":          (20058, 422, "固定元素不能删除，只能改位置"),
    # 04 生成中心（SPEC-DEV-004）
    "INVALID_STATE":           (20009, 409, "当前状态不允许这个操作"),
    "GEN_TASK_NOT_FOUND":      (40436, 404, "生成任务不存在"),
    # 05 音频（SPEC-DEV-005）
    "DUB_NOT_FOUND":           (40437, 404, "配音条目不存在"),
    "TRACK_NOT_FOUND":         (40438, 404, "音轨不存在"),
    "NO_ADOPTED_TRACK":        (20060, 422, "还没有采用的音轨，不能确认"),
    # 06 导出（SPEC-DEV-006）
    "EXPORT_NOT_FOUND":        (40439, 404, "导出任务不存在"),
    "EXPORT_RENDER_FAILED":    (40061, 500, "渲染失败"),
    "REFERENCE_SET_EMPTY":     (40406, 404, "该角色尚未生成参考图集"),
    "BAD_REF_KIND":            (10003, 400, "非法的参考图类型"),
    "READINESS_PROBE_FAILED":  (40015, 500, "就绪度探测失败"),
    "NOT_ROLE_ASSET":          (20016, 422, "仅支持角色卡导入"),
    "ROLE_IMPORT_FAILED":      (40016, 500, "角色卡导入失败"),
    "INVALID_TASK_TYPE":       (10004, 400, "非法的 task_type"),
    "TEMPLATE_TEST_FAILED":    (20017, 422, "模板不可用"),
    # 注：SKILL_NOT_FOUND 早期在此登记过 40407，后技能系统统一用 40420（见下方 M2 段），
    # 两处重复键导致 40407 被覆盖失效，2026-09-15 规范化时删除此处死键，只保留 40420。
    "MODEL_SCAN_FAILED":       (40017, 500, "模型扫描失败"),
    "MODEL_REGISTER_FAILED":   (40018, 500, "模型注册失败"),
    "TASK_NOT_FOUND":          (40408, 404, "任务不存在"),
    "CLEAR_COMFY_FAILED":      (40019, 500, "清理 ComfyUI 缓存失败"),
    "FILE_TOO_LARGE":          (10005, 413, "文件过大"),
    "MAX_CHAPTERS":            (20018, 422, "章节数已达上限"),
    "AI_UNAVAILABLE":          (50005, 503, "AI 提供商不可用"),
    "ERR_INSUFFICIENT_PHOTOS": (20019, 400, "请至少上传 1 张人物参考照"),
    "BR_STORYBOARD_MISSING":   (20020, 422, "请先生成指导板"),
    "EMPTY_PATCH":             (20021, 422, "未提供任何身份卡字段"),
    "INVALID_ACTION":          (10006, 400, "非法的操作类型"),
    "PROJECT_NOT_FOUND":       (40409, 404, "项目不存在"),
    # 阶段⑤前置闸门：角色身份卡（服装/发型/体型）全空时拒绝参考图生成
    "IDENTITY_CARD_INCOMPLETE": (20022, 422, "角色身份卡不完整（服装/发型/体型均未填写）"),
    # QQ 对外生图（/qq/image-generate）专用：本地 ComfyUI 同时只跑 1 个任务，
    # 正忙时拒绝新任务而不是取消别人正在跑的（与页面端点 /t2i/generate 的关键区别）
    "IMG_BUSY": (20023, 409, "本地 ComfyUI 正忙，请稍后再试"),
    "INVALID_PROMPT": (20024, 400, "提示词不能为空"),
    "IMG_NO_TEMPLATE": (20025, 422, "本地生图必须指定有效模板（template_id），模板缺失或不存在，已拒绝回退到 SD1.5 内置流程"),

    # ---- 图生图·提示词反推（two-stage 在线）专用 ----
    # 注：50006~50009 已被创意工坊 INSPIRE_*/I2S_* 占用，此处顺延 50010~50011；
    #     10017 已被 MEMORY_EMPTY 占用，此处顺延 10020。
    "REVERSE_NO_ONLINE":   (50010, 500, "未配置在线模型，请先在设置页配置创作模型（含视觉模型）"),
    "REVERSE_VISION_FAIL": (50011, 500, "视觉反推（阶段1）失败"),
    "REVERSE_BAD_IMAGE":   (10020, 400, "图片无法解码或非图片格式"),

    # ---- 创意工坊 / 灵感卡（server/_creative_extras.py）专用 ----
    # 同样为「未登记 name 回落 500」而补登：这些绝大多数是参数校验，必须为 400 而非 500。
    # 参数类 1xxxx
    "NO_IMAGE":        (10007, 400, "缺少图片"),
    "BAD_IMAGE_URL":   (10008, 400, "图片地址不合法"),
    "UPLOAD_FAIL":     (10009, 400, "图片读取失败"),
    "EMPTY_TITLE":     (10010, 400, "标题不能为空"),
    "EMPTY_ZH":        (10011, 400, "中文名必填"),
    "BAD_PARAMS":      (10012, 400, "参数不完整或不合法"),
    "EMPTY_ITEMS":     (10013, 400, "列表不能为空"),
    "EMPTY_PID":       (10014, 400, "pid 必填"),
    "BAD_ITEMS":       (10015, 400, "items 必须是列表"),
    # 2026-09-28 技能运行时端点使用；码位 10025/10026 已核对无冲突
    "BAD_BODY":        (10025, 400, "请求体格式不正确"),
    "BAD_QUERY":       (10026, 400, "缺少必要查询参数"),
    "EMPTY_CARD":      (10016, 400, "卡片内容必填"),
    # 业务状态类 2xxxx
    "ALREADY_DONE":    (20026, 409, "该记录已处理"),
    "INSPIRE_EMPTY":   (20027, 422, "未产出任何卡片"),
    # 创意工坊·多轮追问润色（/creative/session/{id}/refine）
    "SESSION_RUNNING": (20028, 409, "创作进行中，请等待完成或停止后再追问"),
    "SESSION_NOT_DONE": (20029, 409, "请先完成一次创作再追问"),
    # 创意工坊·角色系统（M1：角色卡重做 + 多角色库）
    "ROLE_NOT_FOUND":      (40410, 404, "角色不存在"),
    "ROLE_BUILTIN_IMMUTABLE": (20030, 422, "内置角色不可删除，但可修改其提示词与准则"),
    "ROLE_NAME_DUP":       (20031, 409, "角色名称已存在"),
    # 创意工坊·技能系统（M2：Skills 体系）
    "SKILL_NOT_FOUND":      (40420, 404, "技能不存在"),
    "SKILL_NAME_DUP":       (20032, 409, "技能名称已存在"),
    "SKILL_BUILTIN_IMMUTABLE": (20033, 422, "内置技能不可删除"),
    "SKILL_ID_INVALID":     (20034, 400, "引用的技能 ID 不存在"),
    # 创意工坊·技能运行时（2026-09-28 对齐官方 Agent Skill 协议新增；码位 20041/20047/20048 已核对无冲突）
    "SKILL_RUNTIME_FAIL":   (20041, 500, "技能运行时不可用（读写运行时状态失败）"),
    "SKILL_DISABLE_FAIL":   (20047, 500, "技能禁用开关写入失败"),
    "SKILL_ARTIFACT_FAIL":  (20048, 500, "读取技能产物失败"),
    # 创意工坊·MCP 集成（M3：角色可挂外部工具协议）
    # 注：文档草案给 MCP_NOT_FOUND 的 40420 已被 SKILL_NOT_FOUND 占用，此处顺延为 40421。
    "MCP_NAME_DUP":         (20042, 409, "MCP 服务名称已存在"),
    "MCP_REGISTER_INVALID": (20043, 400, "MCP 服务注册参数不完整"),
    "MCP_OFFLINE":          (20044, 503, "MCP 服务不可达（连接/握手失败或超时）"),
    "MCP_NOT_FOUND":        (40421, 404, "MCP 服务不存在"),
    "MCP_ID_INVALID":       (20045, 400, "引用的 MCP 服务 ID 不存在"),
    "REFINE_LIMIT":    (20035, 422, "已达追问轮次上限"),
    # 创意工坊·记忆与上下文工程（2026-09-10：核心记忆 / 笔记 / 压缩 / 召回）
    "MEMORY_EMPTY":          (10017, 400, "记忆内容不能为空"),
    "NOTE_EMPTY":            (10018, 400, "笔记内容不能为空"),
    "MEMORY_ID_INVALID":     (10019, 400, "记忆块 ID 不合法"),
    "MEMORY_BLOCK_NOT_FOUND": (40430, 404, "核心记忆块不存在"),
    "NOTE_NOT_FOUND":        (40431, 404, "笔记不存在"),
    "MEMORY_SAVE_FAILED":    (40030, 500, "记忆写入失败"),
    "COMPACT_FAILED":        (20046, 422, "上下文压缩失败"),
    # 第三方模型类 5xxxx
    "INSPIRE_IMAGE_FAIL": (50006, 503, "看图灵感：在线模型未响应"),
    "I2S_FAIL":           (50007, 503, "从图到故事：在线模型未响应"),
    "INSPIRE_BAD_JSON":   (50008, 502, "看图灵感：模型返回非合法 JSON"),
    "I2S_BAD_JSON":       (50009, 502, "从图到故事：模型返回非合法 JSON"),
    # 创作工作台·模型列表 / 测试对话 / Agent 角色卡片（2026-09-09 新增）
    "MODEL_LIST_FAIL":    (50012, 502, "获取可用模型列表失败"),
    "MODEL_TEST_FAIL":    (50013, 502, "模型对话测试失败"),
    "BAD_ROLE":           (10021, 400, "角色定义不完整或不合法"),
    "ROLE_SAVE_FAIL":     (20036, 500, "角色定义保存失败"),
    "USAGE_QUERY_FAIL":   (40020, 500, "查询模型用量失败"),
    "NINE_DOMAINS_FAILED": (40021, 500, "九域分析未产出有效结果"),
    "NINE_DOMAIN_KEY_INVALID": (40022, 400, "无效的九域 key"),
    "EXTRACT_KIND_INVALID": (40023, 400, "资产提取类型无效"),
    "VOICE_BAD_FORMAT":     (40024, 400, "音色音频格式不支持（mp3 / wav / m4a / ogg / aac）"),
    "VOICE_EMPTY":          (40025, 400, "音频文件为空"),
    "NO_DETAILED_STORY":   (20019, 422, "项目中暂无扩写剧本，请先完成剧本扩写"),
    "NINE_DOMAINS_LLM_FAILED": (50012, 500, "九域分析模型调用失败"),
    # 推理监控重构 & 批量生图下发（2026-09-11）：批量计划 / 统一任务列表
    # 号段核对：既有 1xxxx 用到 10019、2xxxx 用到 20046、404xx 用到 40431，
    # 故取 1401x / 24010 避让，且 5 个 name 均为新增无重名。
    "BATCH_PLAN_INVALID":       (14010, 400, "批量计划结构不合法"),
    "BATCH_PLAN_EMPTY":         (14011, 400, "批量计划没有任务条目"),
    "BATCH_PLAN_TOO_LARGE":     (14012, 400, "批量计划超过 500 条上限"),
    "BATCH_PLAN_ITEMS_INVALID": (14013, 400, "批量计划存在校验失败的任务条目"),
    "BATCH_NOT_FOUND":          (24010, 404, "批量计划不存在"),

    # ---- 2026-09-15 规范化补登：全后端 ApiError name 登记缺口一次性补齐 ----
    # 根因同 103 行说明：未登记 name 会静默回落 (40001,500)，把参数/业务错误冒泡成 500。
    # 静态回归 test_creative_extras.py::test_all_api_error_names_registered 已覆盖
    # routers.py + _creative_extras.py + creative/*.py，新增端点漏登记会立刻失败。
    # —— 创意工坊（routers.py /creative/* 端点）——
    "EMPTY_THEME":              (10022, 400, "请输入一句话主题，再触发灵感"),
    "EMPTY_IDEA":               (10023, 400, "请先输入创意点子"),
    "SKILL_BUNDLE_INVALID":     (10024, 400, "技能包数据无法解码（非合法 base64）"),
    "SKILL_RESOURCE_NOT_FOUND": (40422, 404, "技能资源不存在或越界"),
    "INSPIRE_NETWORK":          (50014, 503, "灵感触发网络异常"),
    "INSPIRE_API":              (50015, 502, "灵感触发调用失败"),
    "INSPIRE_PARSE":            (50016, 502, "灵感触发响应解析失败"),
    "POLISH_BAD_JSON":          (50017, 502, "润色返回非合法 JSON"),
    "CREATIVE_FAIL":            (40031, 500, "创意生成失败"),
    # —— 其它模块（同源缺口，一并补齐，避免静态扫描覆盖 routers.py 时漏网）——
    "LLM_CALL_FAILED":          (50018, 502, "分场模型调用失败"),
    "LLM_SPLIT_FAILED":         (50019, 503, "分场拆解调用不到模型"),
    "EXPAND_LLM_FAILED":        (50020, 502, "剧本扩写模型调用失败"),
    "EXTRACT_ONE_LLM_FAILED":   (50013, 502, "单资产提取模型调用失败"),
    "EXPAND_FAILED":            (20038, 422, "剧本扩写未产出有效详细剧本"),
    "ARCHIVE_CLEAR_FAILED":     (40032, 500, "清空本集资产失败"),
    "NO_FILE":                  (20037, 422, "无可导出的图片文件"),
    "TASK_ACTIVE":              (20039, 409, "进行中的任务不可清除"),
    "WORKFLOW_UNUSABLE":        (20040, 422, "该工作流无法被参考图生成识别"),
    "GIT_LOG_FAILED":           (40033, 500, "读取提交记录失败"),
    "LOG_READ_FAILED":          (40034, 500, "读取日志失败"),

    # ---- 沙雕动画模块（旁路，纯手搓零模型）2026-09-28 登记 ----
    # 号段 411xx（设计文档 §7.1，与开发手册 §5 一致）
    "SHADIAO_BAD_PARAMS":     (41100, 400, "沙雕模块参数错误"),
    "SHADIAO_BAD_FILE":       (41101, 400, "沙雕模块文件格式不支持"),
    "SHADIAO_FILE_TOO_LARGE": (41102, 413, "沙雕模块文件超过 50MB 上限"),
    "SHADIAO_CSV_BAD":        (41103, 400, "沙雕模块 CSV 解析失败"),
    "SHADIAO_NOT_FOUND":      (41104, 404, "沙雕模块资源不存在"),
    "SHADIAO_CONFLICT":       (41105, 409, "沙雕模块资源冲突"),

    # ---- SPEC-DEV-001（2026-12-03）剧本与内容策划模块 v2 ----
    # 编号已对照全表空闲区间（1xxxx 到 50025 无占用），未登记将静默回落 500（红线）。
    "SCRIPT_NO_SEASON":        (20050, 422, "项目尚无剧集结构"),
    "SCRIPT_LOCKED":           (20051, 409, "对象已锁定，禁止修改"),
    "SCRIPT_STRUCTURE_ONLY_V2":(20052, 409, "旧结构项目只读，请新建 v2 项目"),
    "SCRIPT_VERSION_CONFLICT": (20053, 409, "版本对比目标无效"),
    "SCRIPT_REORDER_LOCKED":   (20054, 409, "锁定对象不可移动"),
    "SCRIPT_EPISODE_NOT_FOUND":(40423, 404, "剧集不存在"),
    "SCRIPT_SCENE_NOT_FOUND":  (40424, 404, "场不存在"),
    "SCRIPT_LINE_NOT_FOUND":   (40425, 404, "台词不存在"),
    "SCRIPT_VERSION_NOT_FOUND":(40426, 404, "剧本版本不存在"),
    # 03 分镜（SPEC-DEV-003）
    "SCRIPT_SHOT_NOT_FOUND":   (40427, 404, "镜头不存在"),
    "SCRIPT_IMPORT_BAD_FORMAT":(10027, 400, "仅支持 txt/pdf/docx"),
    "SCRIPT_IMPORT_PARSE_FAILED": (40035, 500, "文档解析失败"),
    "SCRIPT_EXPORT_FAILED":    (40036, 500, "剧本导出失败"),
    "SCRIPT_RESTORE_FAILED":   (40037, 500, "版本回滚失败"),
    "SCRIPT_OUTLINE_LLM_FAILED":  (50021, 504, "分集大纲生成失败"),
    "SCRIPT_BIO_LLM_FAILED":      (50022, 504, "人物小传生成失败"),
    "SCRIPT_EVENTS_LLM_FAILED":   (50023, 504, "事件抽取失败"),
    "SCRIPT_REVIEW_LLM_FAILED":   (50024, 504, "审稿失败"),
    "SCRIPT_CHAR_NOT_FOUND":      (40038, 404, "剧本角色不存在"),
    "SCRIPT_BIO_LOCKED":          (40039, 409, "人物小传已锁定，先解锁再改"),
    "SCRIPT_REL_NOT_FOUND":       (40040, 404, "人物关系不存在"),
    "SCRIPT_EVENT_NOT_FOUND":     (40041, 404, "章节事件不存在"),
    "SCRIPT_EXPAND_LLM_FAILED":   (50025, 504, "单场详写失败"),
    # 预存遗漏（routers_projects.py:853 使用但未登记，会静默回落 HTTP 500）
    "EXTRACT_DRAFT_INVALID":      (40042, 400, "提取草稿格式错误"),
}


class ApiError(Exception):
    def __init__(self, name, detail=None, http_status=None):
        meta = ERROR_CODES.get(name, (40001, 500, "系统内部错误"))
        self.code = meta[0]
        self.http_status = http_status or meta[1]
        self.message = detail or meta[2]
        super().__init__(self.message)


def ok(data=None, message="ok", code=0):
    return envelope(code, data, message)


def ok_envelope(code=0, data=None, message="ok"):
    return envelope(code, data, message)
