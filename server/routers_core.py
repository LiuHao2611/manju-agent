# -*- coding: utf-8 -*-
"""全部 /api/v1 路由（按 SCHEMA_INDEX §3 契约）。

⚠️ 重建说明（2026-08-08）
原 routers.py 源码在一次编辑中被误清空；运行期唯一被正确编译且长期验证可运行的产物是
`__pycache__/routers_compiled.cpython-313.pyc`（由原始 routers.py 编译，含全部 90+ 端点以及
BR-003 分镜时长重分配等修复；已从 `routers.cpython-313.pyc` 拷出独立留存，避免被主缓存覆盖）。
为在「恢复可编辑性」与「零手抄风险」之间取得平衡，本文件采用「门面 + 定点覆盖」策略：

  1. 从 .pyc 载入已编译模块 `routers_compiled` 并执行，再 `from routers_compiled import *`，
     使 `api`（含全部路由）与所有 handler / helper 原样复用，行为 100% 等价于已验证产物；
  2. 对确需修改的端点（如 split_story，需适配 ai_local 新的 {segments, meta} 契约）
     先删除旧路由、再以新实现重新注册。

未来若要修改其它端点：把该端点的实现从 routers_compiled 平移为明文源码，删除旧路由后
用相同装饰器重新注册即可；不要直接改写 .pyc。任何改动必须同步更新 PROJECT_MAP.md §3.1。

⚠️ 可复现性 / 审计说明（2026-08-14 治理 #260）
- 本 .pyc 已纳入 git 跟踪（`server/_vendor/routers_compiled.cpython-313.pyc`），是 90+ 核心端点的
  权威编译产物；本文件（facade + P0–P4 明文增量）亦须提交 git，二者共同构成可复现的路由层。
- 可读兜底产物（已生成，供审计，非加载）：
  · `server/_vendor/routers_compiled.routes.txt` —— 从 .pyc 反汇编提取的「方法+路径」端点清单（101 条）；
  · `server/_vendor/routers_compiled.disasm.txt` —— 完整 `dis` 反汇编（cpython-313 无现成反编译器，
    此为唯一人类可读的 .pyc 记录）。
- 完整「.pyc → 明文 routers.py」还原：因 cpython-313 缺少可用反编译器（pycdc/decompyle3 均不支持），
  静默全量重写 90+ 端点风险高（易回归，违反无创性铁律）。故保留 facade 架构，待后续「分阶段、带回归测试」
  的明文迁移专项处理；迁移前以本 facade + .pyc + routes.txt 保证 git 可复现与可审计。
"""
import os
import sys
import asyncio
import importlib.util
import logging
import json
import time
import io
import zipfile
import uuid
import shutil
import subprocess
import threading
import queue
import re

logger = logging.getLogger("routers")

_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
# 优先从明文源码加载，方便维护；源码缺失或仍含反编译错误标记时回退到 .pyc 编译产物。
_VENDOR_PY = os.path.join(_SERVER_DIR, "_vendor", "routers_compiled.py")
_VENDOR_PYC = os.path.join(_SERVER_DIR, "_vendor", "routers_compiled.cpython-313.pyc")
_CACHE_PYC = os.path.join(_SERVER_DIR, "__pycache__", "routers_compiled.cpython-313.pyc")

def _source_is_usable(path: str) -> bool:
    """检查反编译后的源码是否已修复干净（不含反编译器残留的错误标记）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return False
    # 残留 __CHAOS_PY_* / [PYERR>] 等标记表示反编译未修复，不能替代 .pyc
    if "__CHAOS_PY_" in text or "[PYERR>]" in text:
        return False
    return True

# 默认优先从明文源码加载，方便维护；源码缺失或仍含反编译错误标记时回退到 .pyc。
# 可通过 USE_COMPILED=1 强制使用已验证的 .pyc 编译产物。
_force_pyc = os.environ.get("USE_COMPILED", "").lower() in ("1", "true", "yes")
if not _force_pyc and os.path.exists(_VENDOR_PY) and _source_is_usable(_VENDOR_PY):
    _COMPILED_PATH = _VENDOR_PY
    _LOAD_KIND = "source"
else:
    _COMPILED_PATH = _VENDOR_PYC if os.path.exists(_VENDOR_PYC) else _CACHE_PYC
    _LOAD_KIND = "pyc"

logger.info("[routers] loading routers_compiled from %s (kind=%s)", _COMPILED_PATH, _LOAD_KIND)

# 1) 载入权威实现（源码优先，.pyc 兜底）
_spec = importlib.util.spec_from_file_location("routers_compiled", _COMPILED_PATH)
routers_compiled = importlib.util.module_from_spec(_spec)
sys.modules["routers_compiled"] = routers_compiled  # 注册后 `from routers_compiled import *` 才可解析
_spec.loader.exec_module(routers_compiled)

# 2) 复用其中的 api（全部路由）与所有公开符号
#    冻结(PyInstaller)时 `routers_compiled` 由 importlib 按路径加载并注册进 sys.modules，
#    此处改为运行时把公开符号注入全局，避免 `from X import *` 的静态分析报找不到模块。
for _name, _val in vars(routers_compiled).items():
    if not _name.startswith("_"):
        globals()[_name] = _val

# 覆盖实现所需的依赖（来自原模块 / 公共模块）
from fastapi import Request, UploadFile, File, Form, BackgroundTasks  # noqa: F401
import re  # noqa: F401
import requests  # noqa: F401
from common import ok, ApiError  # noqa: F401
from fastapi.responses import FileResponse, StreamingResponse  # noqa: F401
from ai_local import (  # noqa: F401
    split_story_with_llm, ollama_list_models, extract_assets_from_story, extract_single_asset,
    _call_online_llm, comfy_available, _ollama_running_info, generate_comic,
    _comfy_img2img, _comfy_inpaint, _comfy_outpaint, _comfy_upscale,
    _comfy_img2img_with_controlnet, _comfy_img2img_with_ipadapter,
    _comfy_img2img_custom,
    _get_comfy_upscale_model, reverse_prompt, face_restore, OUTPUTS,
    txt2img_generate, _default_t2i_templates, _normalize_t2i_template,
    _stop_comfy_execution,
    # 文生图/图生图左侧参数注入校验（2026-09-01 加）：
    # 详见 ai_local._check_param_injection 注释 + AGENTS.md 红线。
    _inject_t2i_prompts, _check_param_injection,
    _get_comfy_poll_timeout,
    analyze_nine_domains, complete_single_nine_domain,
)
from online_img_gen import (
    online_generate_image, get_img_online_config, get_online_img_models, ONLINE_IMAGE_PROVIDERS,
)
from features.reverse_prompt import (
    reverse_two_stage, reverse_two_stage_stream,
    list_reverse_history, get_reverse_record, delete_reverse_record,
    list_reverse_models,
)
from online_video_gen import get_online_video_models, aggregate_video_models
_body = getattr(routers_compiled, "_body")
_clean = getattr(routers_compiled, "_clean")
_redistribute_durations = getattr(routers_compiled, "_redistribute_durations")
# @引用解析（资产胶囊）：私有函数不随 `from routers_compiled import *` 重导出，
# 需显式桥接，供 tests/test_drag_refs.py 单测导入（业务逻辑本体在编译产物中）。
_reconcile_segment_refs = getattr(routers_compiled, "_reconcile_segment_refs")
from db import (  # noqa: F401
    get_conn, fetch_all, uid, SINGLE_USER_ID, log_operation, insert_row,
    count_rows, list_rows, get_by_id, TABLES, get_setting, set_setting, fetch_one,
)

# 定点覆盖区（START）
# ======================================================================

# --- generate_segment：透传 engine 参数并增强可观测性 ---
_GEN_PATH = "/projects/{project_id}/segments/{segment_id}/generate"
_GEN_FULL = (getattr(api, "prefix", "") or "") + _GEN_PATH
for _i in range(len(api.routes) - 1, -1, -1):
    if getattr(api.routes[_i], "path", None) == _GEN_FULL:
        del api.routes[_i]


# --- _reconcile_segment_refs：修复编译版中「反了的 @提及解析」 ---
# 编译版（_vendor/routers_compiled.py:974）有三处缺陷，使分镜里的 @[资产名] 永远
# 解析不出引用、shots.asset_refs 恒为 []，worker 生成时取不到资产 ——
# 表现为「明明在界面提及/绑定了资产，生成的视频却和资产无关」：
#   1) `if text: return found` —— 有文本时直接返回空集（应为 not text）
#   2) `if aid: continue`      —— 命中资产反而跳过（应为 not aid）
#   3) `for r in []:`          —— 遍历空列表，前端已解析好的 asset_refs 被整体丢弃
def _reconcile_segment_refs(shots, name_to_id):
    """汇总分镜资产引用：前端结构化 asset_refs 优先，再从文本 @[名称] / @名称 兜底解析。

    返回片段级去重后的 asset_id 列表（≤9，BR-009），并把每个 shot 的 asset_refs
    规范化为对象数组写回，供 worker 生成时注入（IP-Adapter 角色 / ControlNet 场景）。
    """
    mention_re = re.compile(r"@\[([^\]]+)\]|@([\u4e00-\u9fa5A-Za-z0-9_·.\-]+)")

    def _resolve_mentions(text):
        found = []
        if not text:
            return found
        for m in mention_re.finditer(text):
            nm = (m.group(1) or m.group(2) or "").strip()
            aid = name_to_id.get(nm)
            if not aid:
                continue  # 未命中资产名才跳过（编译版此处为 `if aid: continue`，逻辑反了）
            if aid not in found:
                found.append(aid)
        return found

    seg_unique = []
    for s in (shots or []):
        ids = []
        # 前端已解析好的结构化引用优先（含 stage_id，可注入对应阶段人脸向量）
        for r in (s.get("asset_refs") or []):
            aid = r.get("asset_id") if isinstance(r, dict) else r
            if aid and aid not in ids:
                ids.append(aid)
        text_blob = " ".join([
            s.get("description") or s.get("content") or "",
            s.get("image_prompt") or "",
            s.get("voiceover") or "",
            s.get("dialogue") or "",
            s.get("setting") or "",
        ])
        for aid in _resolve_mentions(text_blob):
            if aid not in ids:
                ids.append(aid)
        uniq = ids[:9]
        s["asset_refs"] = [{"asset_id": x, "asset_type": "role", "used_in": "shot"} for x in uniq]
        for x in uniq:
            if x not in seg_unique:
                seg_unique.append(x)
    return seg_unique


# put_shots（编译版）在模块内按全局名查找该函数，回写使其使用修正版
routers_compiled._reconcile_segment_refs = _reconcile_segment_refs


def _resolve_t2i_size(body):
    """从请求体解析出图尺寸：优先 width/height，其次 resolution(WxH)，再次 单数字resolution+ratio，最后 ratio。"""
    w = body.get("width")
    h = body.get("height")
    if w and h and int(w) > 0 and int(h) > 0:
        return int(w), int(h)
    res = str(body.get("resolution") or "")
    m = re.match(r"(\d+)\s*[xX]\s*(\d+)", res)
    if m:
        return int(m.group(1)), int(m.group(2))
    ratio = (body.get("ratio") or "").replace("：", ":")
    _ASP = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0,
            "4:3": 4 / 3, "3:4": 3 / 4, "21:9": 21 / 9}
    if re.match(r"^\d+$", res) and ratio in _ASP:
        long_edge = int(res)
        a = _ASP[ratio]
        if a >= 1:
            return long_edge, max(64, round(long_edge / a))
        return max(64, round(long_edge * a)), long_edge
    table = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1024, 1024),
             "4:3": (1024, 768), "3:4": (768, 1024), "21:9": (1280, 544)}
    if ratio in table:
        return table[ratio]
    return 1024, 576


def _list_t2i_templates():
    """读取文生图模板库（settings.t2iTemplates）；首次访问用内置多风格预设播种。"""
    conn = get_conn()
    try:
        stored = get_setting(conn, "t2iTemplates") or []
        if not stored:
            defaults = _default_t2i_templates()
            set_setting(conn, "t2iTemplates", defaults)
            return defaults
        # 每次读取都重新规范化（幂等）：旧模板自动补「可编辑参数 → 占位符」，
        # 前端列表与生成方拿到一致的最新版 workflow（否则前端提示会基于过期模板误判）。
        return [_normalize_t2i_template(t) for t in stored]
    finally:
        conn.close()


def _resolve_t2i_template_from_body(body):
    """从请求体解析模板：内联 dict（页面导入「立即使用」）或 template_id（设置中的模板配置）。"""
    inline = body.get("template")
    if isinstance(inline, dict):
        return _normalize_t2i_template(inline)
    tid = body.get("template_id")
    if not tid:
        return None
    for t in _list_t2i_templates():
        if t.get("id") == tid:
            return _normalize_t2i_template(t)
    return None


# ======================================================================
# 定点覆盖区（END）
# ======================================================================

# ======================================================================
# Director Agent Core 端点（full 版接线：POST /projects/{id}/director-run）
# ======================================================================
import threading  # noqa: E402


# ======================================================================
# P3 M3 长期记忆 / 资产沉淀（跨项目复用，编排层可插拔）
# ----------------------------------------------------------------------
# 衔接（手册 §0.3）：角色卡复用 P1 M4 import_role_card 深拷贝；风格锚点/ LoRA 复用 P0 表。
# 红线（§5）：禁浅拷贝引用；禁 hash() 生成 ID（用 db.uid）。
# ======================================================================
from features.memory_store import (  # noqa: E402
    remember_project as _mem_remember,
    recommend_for_new_project as _mem_recommend,
    import_to_project as _mem_import,
)


def _resource_estimate(project_id):
    """GET /resource/estimate 内核：决定参考图并行度（文档 §3.3 智能并行策略）。

    输入：资源状态（ComfyUI 可用性 + 运行中任务数）
    处理：ComfyUI 可用 且 无运行任务 → 并行度=5；否则 → 1（绝不静默降级，前端据返回提示）
    输出：{comfy_available, running_tasks, recommended_parallelism}
    """
    try:
        from capabilities.consistency import ConsistencyCapability
        cap = ConsistencyCapability()
        ready = bool(getattr(cap, "is_ready", lambda: True)())
    except Exception:
        ready = False
    conn = get_conn()
    try:
        running = fetch_one(conn, "SELECT COUNT(*) AS n FROM asset_ref_tasks WHERE status='running'")
    finally:
        conn.close()
    running_n = int((running or {}).get("n") or 0)
    rec = 5 if (ready and running_n == 0) else 1
    return {"comfy_available": ready, "running_tasks": running_n,
            "recommended_parallelism": rec}


def _jload(s, default=None):
    if default is None:
        default = {}
    try:
        v = json.loads(s) if s else None
        return v if isinstance(v, dict) else default
    except Exception:
        return default


def _norm_err_msg(s):
    """修复「UTF-8 字节被误按 GBK 解码」的乱码（评审修订 #7）。

    正常中文走 s.encode('gbk').decode('utf-8') 必然抛异常 → 原样返回，不会误伤；
    纯 ASCII 两步都成功但结果相同，亦无害。
    """
    if not s:
        return ""
    if not isinstance(s, str):
        s = str(s)
    try:
        fixed = s.encode("gbk").decode("utf-8")
        if fixed and "\ufffd" not in fixed:
            return fixed
    except Exception:
        pass
    return s


def _first_image_url(imgs):
    """从 image_tasks.result.images 取首个可用图片地址（兼容 str / dict 两种形态）。"""
    if not isinstance(imgs, list):
        return ""
    for it in imgs:
        if isinstance(it, str) and it:
            return it
        if isinstance(it, dict):
            for k in ("url", "path", "image_url", "file", "filename"):
                if it.get(k):
                    return it[k]
    return ""


# ======================================================================
# 本地硬件占用实时监控（全局悬浮球 HardwareMonitor 数据源）
# ----------------------------------------------------------------------
# 设计：后端常驻一个后台采样线程（1s 一次），采集
#   · CPU / 内存 / 磁盘：psutil（已装入后端 venv，跨平台最稳）
#   · GPU：nvidia-smi（NVIDIA 驱动自带，利用率/显存/温度/功耗最准的来源）
# 前端悬浮球每秒轮询本端点，直接返回最新快照 → 零阻塞、不重复 spawn 进程。
# 任一采集失败（无 N 卡 / psutil 缺失 / nvidia-smi 异常）按字段置 None 并打
# WARNING，绝不静默抛错（CLOSE-02 精神）。所有数值为采样时刻的真实瞬时值。
# ======================================================================
import subprocess as _sp  # noqa: E402
