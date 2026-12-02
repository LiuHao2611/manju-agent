"""离线 schema 注册表（Layer 0 的 widget 映射依据）。

设计文档《通用 ComfyUI 工作流兼容层设计》§2.4 规定 schema 来源优先级：
    1) 运行时 /object_info[node_type].input.required + optional（最权威，有序）
    2) 内置离线 schema 注册表（从真实工作流文件 + ComfyUI 标准节点反推，覆盖图像域）
    3) 两者都缺 -> 降级：只转 links，widgets_values 原样保留为 _widgets_values 标记

本模块实现第 2 层（内置离线注册表）。所有条目均来自「证据基线」真实文件
（D:\\AI\\json\\宗师工作流们）反推，或 ComfyUI 公开稳定标准节点定义，
绝不平空臆造 widget 字段名（铁律 11：精确标识符零容错）。

每个条目的结构：
    {
        "widgets": [字段名...],   # widget 型输入字段名，按 widgets_values 顺序排列（含隐藏占位）
        "hidden":  {字段名...},   # 隐藏 widget 子集：占位但不导出为 API input（如 control_after_generate）
    }

转换规则（见 workflow_normalizer.py）：
    - widgets_values[i] 对应 widgets[i]；i 超出 len(widgets) 的多余值视为 UI-only widget 丢弃。
    - 字段名在 hidden -> 跳过不导出。
    - 字段名已被 inputs[] 的 link 覆盖 -> link 优先，widget 值跳过。
    - 未在本表登记的类型 -> 走降级（_widgets_values + unmapped 报告），绝不硬猜。

注意：EmptyLatentImage 的 widget 顺序按证据基线黄金对实测为 [height, width, batch_size]
（UI widgets_values=[720,1280,1] 对应 API width=1280,height=720,batch_size=1），
与设计文档 §2.2 表格所写 [width, height, batch_size] 顺序相反；本表以实测为准，
此处属设计文档笔误，已按机器判定结果修正（见 PROJECT_MAP §13）。
"""

from __future__ import annotations

from typing import Dict, Optional


# ---------------------------------------------------------------------------
# 内置离线 schema（图像域）
# ---------------------------------------------------------------------------
SCHEMA: Dict[str, dict] = {
    # ---- 采样器 ----
    "KSampler": {
        "widgets": [
            "seed", "control_after_generate", "steps", "cfg",
            "sampler_name", "scheduler", "denoise",
        ],
        "hidden": {"control_after_generate"},
    },
    "KSamplerAdvanced": {
        "widgets": [
            "noise_seed", "control_after_generate", "steps", "cfg",
            "sampler_name", "scheduler", "start_at_step", "end_at_step",
            "return_with_leftover_noise",
        ],
        "hidden": {"control_after_generate"},
    },
    "SamplerCustom": {
        "widgets": ["add_noise", "noise_seed", "control_after_generate", "cfg"],
        "hidden": {"control_after_generate"},
    },
    "SamplerCustomAdvanced": {
        # noise / guider / sampler / sigmas / latent 全为 link 输入，无 widget
        "widgets": [],
    },

    # ---- 底模加载器 ----
    "UNETLoader": {"widgets": ["unet_name", "weight_dtype"]},
    "UnetLoaderGGUF": {"widgets": ["unet_name"]},
    "CheckpointLoaderSimple": {"widgets": ["ckpt_name"]},
    "CheckpointLoader": {"widgets": ["config_name", "ckpt_name"]},

    # ---- CLIP / VAE 加载器 ----
    "CLIPLoader": {"widgets": ["clip_name", "type", "device"]},
    "DualCLIPLoader": {"widgets": ["clip_name1", "clip_name2", "type", "device"]},
    "DualCLIPLoaderGGUF": {"widgets": ["clip_name1", "clip_name2", "type", "device"]},
    "VAELoader": {"widgets": ["vae_name"]},
    "VAELoaderKJ": {"widgets": ["vae_name", "device"]},

    # ---- LoRA ----
    "LoraLoader": {"widgets": ["lora_name", "strength_model", "strength_clip"]},
    "LoraLoaderModelOnly": {"widgets": ["lora_name", "strength_model"]},

    # ---- 文本 / 条件编码 ----
    "CLIPTextEncode": {"widgets": ["text"]},
    "ConditioningZeroOut": {"widgets": []},

    # ---- 采样辅助（flow 系 / flux2 系）----
    "ModelSamplingAuraFlow": {"widgets": ["shift"]},
    "BasicScheduler": {"widgets": ["scheduler", "steps", "denoise"]},

    # ---- latent ----
    # 实测顺序 [height, width, batch_size]，见模块 docstring 说明
    "EmptyLatentImage": {"widgets": ["height", "width", "batch_size"]},

    # ---- VAE 编解码 ----
    "VAEEncode": {"widgets": []},
    "VAEEncodeForInpaint": {"widgets": ["grow_mask_by"]},
    "VAEDecode": {"widgets": []},
    "VAEDecodeTiled": {"widgets": ["tile_size", "overlap", "temporal_size"]},

    # ---- 输入 / 输出 ----
    "LoadImage": {"widgets": ["image", "upload"]},
    "SaveImage": {"widgets": ["filename_prefix"]},
    "PreviewImage": {"widgets": []},

    # ---- 第三方自定义节点（证据基线实测）----
    "Seed (rgthree)": {
        # widgets_values 共 4 个值，仅第 1 个对应 seed input，其余为 UI-only 控件
        "widgets": ["seed"],
    },
    "LayerUtility: PurgeVRAM V2": {"widgets": ["purge_cache", "purge_models"]},
    "LayerUtility: ImageScaleByAspectRatio V2": {
        "widgets": ["aspect_ratio", "method", "scale_to_side", "scale_to_length", "crop"],
    },
}


def get_schema(class_type: str) -> Optional[dict]:
    """返回某节点类型的离线 widget schema，未登记返回 None（触发降级）。

    预留扩展点：未来可在查无内置 schema 时回退到运行时 /object_info
    （见设计文档 §2.4 第 1 优先级），当前 M1 仅实现离线注册表。
    """
    return SCHEMA.get(class_type)


def has_schema(class_type: str) -> bool:
    return class_type in SCHEMA
