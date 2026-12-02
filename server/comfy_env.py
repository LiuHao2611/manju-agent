# -*- coding: utf-8 -*-
"""ComfyUI 安装根目录定位 + 权重自动发现（手册 §5.1 / §5.2 权重引用）。

用户已授权修改节点参数与权重配置（2026-08-09）。本模块把「权重文件名」与
「权重落盘位置」解耦：代码不再硬编码猜测的权重名，而是

  1) 优先使用显式指定（settings / 环境变量，即「用户修改权重」的入口）；
  2) 否则扫描秋葉 ComfyUI 的 models/<subdir> 自动挑首个匹配文件；
  3) 都没有 → 抛清晰 RuntimeError，指明去哪个目录放什么权重。

所有返回均为 ComfyUI 节点所需的「文件名」（ckpt_name / ipadapter_file /
clip_name / control_net_name ...），而非绝对路径。
"""
import os
import glob
import json
import time

_DEFAULT_COMFY_ROOT = None  # 不写死本机路径；未配置时显式报错，由用户通过「设置」或 MANJU_COMFY_ROOT 提供

# 占位文件（aki 整合包自带，非真实权重），扫描时跳过
_PLACEHOLDER_NAMES = {
    "put_checkpoints_here",
    "put_clip_vision_models_here",
    "put_controlnets_and_t2i_here",
    "_output_images_will_be_put_here",
    "请在此处放置放大模型",
}

# get_comfy_root 结果短 TTL 缓存（2026-09-25 历史记录加载优化）：
# 原实现每次调用都新开一个 SQLite 连接查 settings('comfy.root')，实测热调用
# ~141ms/次；而 routers._find_image_path 会对历史列表里的「每张图」各调一次
# get_comfy_output_dir —— 一页 40 条 × 每条多图 = 几十次连接开销，是历史
# tab 打开慢的主因。加 3s TTL：单次请求内的几十次调用只做 1 次真实查询；
# 设置页改 comfy.root / 环境变量变化最多 TTL 秒后生效（生图链路语义不变）。
_ROOT_CACHE = {"root": None, "ts": 0.0}
_ROOT_CACHE_TTL = 3.0


def invalidate_comfy_root_cache():
    """立即失效 comfy root 缓存（设置页保存 comfy.root 后可调用；不调用也会在 TTL 内自然过期）。"""
    _ROOT_CACHE["ts"] = 0.0


def get_comfy_root():
    """定位秋葉 ComfyUI 安装根（含 models/ 与 output/）。

    覆盖优先级：环境变量 MANJU_COMFY_ROOT > settings(comfy.root) > 默认 aki-v3.2。
    结果带 3s 进程内缓存（见 _ROOT_CACHE 注释）；仅缓存成功解析的路径，
    未配置时的 RuntimeError 不缓存（用户补配置后立即可用）。
    """
    c = _ROOT_CACHE
    if c["root"] and (time.monotonic() - c["ts"]) < _ROOT_CACHE_TTL:
        return c["root"]
    root = None
    env = os.environ.get("MANJU_COMFY_ROOT")
    if env and os.path.isdir(env):
        root = env
    if root is None:
        try:
            import db
            conn = db.get_conn()
            try:
                row = conn.execute(
                    "SELECT value FROM settings WHERE key=?", ("comfy.root",)).fetchone()
                if row and row["value"]:
                    raw = row["value"]
                    try:
                        # settings 接口统一对字符串做 JSON 序列化（含引号与转义），先尝试反序列化
                        p = json.loads(raw)
                    except Exception:
                        # 兼容旧数据：去除可能存在的引号
                        p = str(raw).strip().strip('"').strip("'")
                    if p and isinstance(p, str) and os.path.isdir(p):
                        root = p
            finally:
                conn.close()
        except Exception:
            pass
    if root is None and _DEFAULT_COMFY_ROOT and os.path.isdir(_DEFAULT_COMFY_ROOT):
        root = _DEFAULT_COMFY_ROOT
    if root is None:
        raise RuntimeError(
            "未配置 ComfyUI 安装根目录：请在「设置」页面填写 ComfyUI 根目录，"
            "或设置环境变量 MANJU_COMFY_ROOT 指向秋葉 ComfyUI 安装目录（含 models/ 与 output/）。")
    c["root"] = root
    c["ts"] = time.monotonic()
    return root


def get_comfy_output_dir():
    """ComfyUI 写出图像的目录（SaveImage 默认落到 <root>/output）。"""
    return os.path.join(get_comfy_root(), "output")


def discover_weight(subdir, patterns, explicit=None, what="权重文件", prefer=None):
    """返回 ComfyUI 节点应填的权重文件名；缺失则抛清晰错误。

    subdir: 相对 models/ 的子目录，如 'checkpoints' / 'ipadapter' / 'clip_vision' / 'controlnet'
    patterns: 通配符列表，如 ['*.safetensors', '*.ckpt']
    explicit: 用户/设置显式指定的文件名（无需扫描，直接信任）
    what: 报错时对人友好的权重名称
    prefer: 可选 glob 通配符列表（如 ['*anime*','*manga*']）。命中 prefer 的文件
            优先排序在前，用于「自动挑选更合适的底模」（如漫画优先动漫底模）。
            未命中 prefer 时回退到稳定排序的首个文件。
    """
    if explicit and isinstance(explicit, str) and explicit.strip():
        name = explicit.strip()
        # 显式指定时必须先确认文件存在，否则把「配置写错 / 模型没下载」的含糊报错
        # 提前为「哪个文件、应放到哪、当前有哪些可用」的清晰提示。
        root = get_comfy_root()
        scan_dir = os.path.join(root, "models", subdir)
        if os.path.isfile(os.path.join(scan_dir, name)):
            return name
        # 兼容子目录或绝对路径：只要 basename 匹配也算命中
        for pat in patterns:
            for f in glob.glob(os.path.join(scan_dir, "**", pat), recursive=True):
                if os.path.isfile(f) and os.path.basename(f) == name:
                    return os.path.basename(f)
        # 未找到 -> 列出可用文件，帮助用户改配置
        available = []
        if os.path.isdir(scan_dir):
            for pat in patterns:
                for f in glob.glob(os.path.join(scan_dir, "**", pat), recursive=True):
                    if os.path.isfile(f) and os.path.basename(f).lower() not in _PLACEHOLDER_NAMES:
                        available.append(os.path.basename(f))
        available = sorted(set(available))
        avail_str = ", ".join(available[:5]) if available else "无"
        raise RuntimeError(
            "本地配置指定的 %s 不存在：%s\n"
            "请把它放入 ComfyUI 的 models/%s 目录（或子目录），或在「设置」中改选一个已安装的模型。\n"
            "当前可用：%s"
            % (what, name, subdir, avail_str)
        )
    root = get_comfy_root()
    scan_dir = os.path.join(root, "models", subdir)
    found = []
    if os.path.isdir(scan_dir):
        for pat in patterns:
            found.extend(glob.glob(os.path.join(scan_dir, pat)))
    found = [
        f for f in found
        if os.path.isfile(f)
        and os.path.basename(f).lower() not in _PLACEHOLDER_NAMES
    ]
    if found:
        # 稳定排序后取首个，避免随机抖动；若指定 prefer 则把命中项排到最前
        ordered = sorted(found)
        if prefer:
            preferred = []
            rest = []
            for f in ordered:
                name = os.path.basename(f).lower()
                if any(glob.fnmatch.fnmatch(name, p.lower()) for p in prefer):
                    preferred.append(f)
                else:
                    rest.append(f)
            if preferred:
                ordered = preferred + rest
        return os.path.basename(ordered[0])
    raise RuntimeError(
        "缺少%s：请在秋葉 ComfyUI 的 models/%s 目录放入对应权重文件"
        "（如 %s）。扫描目录: %s"
        % (what, subdir, " / ".join(patterns), scan_dir))
