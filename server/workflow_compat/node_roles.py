"""Layer 1 — 节点角色注册表 Role Registry。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 1：
    定义角色枚举（解耦具体 class_type），每角色配一组 class_type 匹配规则
    （精确 + 前缀 + 正则）。新增节点 = 只加一条注册，不改核心逻辑。

角色语义：
    - TEXT_POS / TEXT_NEG 是拓扑语义（正/负向文本编码器），classify() 对
      CLIPTextEncode 只给 CONDITION（结构性角色），正/负向由 architecture_probe
      按连接到 sampler 的槽位细化，见 arch_profiles.py / architecture_probe.py。
"""

from __future__ import annotations

import re
from enum import Enum
from typing import List, Tuple


class Role(str, Enum):
    MODEL_LOADER = "model_loader"
    CLIP_LOADER = "clip_loader"
    VAE_LOADER = "vae_loader"
    LORA = "lora"
    TEXT_POS = "text_pos"
    TEXT_NEG = "text_neg"
    ZERO_OUT = "zero_out"
    CONDITION = "condition"
    GUIDER = "guider"
    SAMPLER = "sampler"
    SCHEDULER = "scheduler"
    NOISE = "noise"
    SIGMAS = "sigmas"
    LATENT = "latent"
    VAE_ENCODE = "vae_encode"
    VAE_DECODE = "vae_decode"
    OUTPUT_IMAGE = "output_image"
    PASSTHROUGH = "passthrough"
    UNKNOWN = "unknown"


# 精确匹配：class_type -> Role
EXACT: dict = {
    # 采样器
    "KSampler": Role.SAMPLER,
    "KSamplerAdvanced": Role.SAMPLER,
    "SamplerCustom": Role.SAMPLER,
    "SamplerCustomAdvanced": Role.SAMPLER,
    "KSamplerSelect": Role.SAMPLER,
    # 底模加载器
    "UNETLoader": Role.MODEL_LOADER,
    "UnetLoaderGGUF": Role.MODEL_LOADER,
    "CheckpointLoaderSimple": Role.MODEL_LOADER,
    "CheckpointLoader": Role.MODEL_LOADER,
    "UnetLoader": Role.MODEL_LOADER,
    # CLIP / VAE 加载器
    "CLIPLoader": Role.CLIP_LOADER,
    "DualCLIPLoader": Role.CLIP_LOADER,
    "DualCLIPLoaderGGUF": Role.CLIP_LOADER,
    "CLIPLoaderKJ": Role.CLIP_LOADER,
    "VAELoader": Role.VAE_LOADER,
    "VAELoaderKJ": Role.VAE_LOADER,
    # LoRA
    "LoraLoader": Role.LORA,
    "LoraLoaderModelOnly": Role.LORA,
    # 文本 / 条件
    "CLIPTextEncode": Role.CONDITION,
    "ConditioningZeroOut": Role.ZERO_OUT,
    "ConditioningCombine": Role.CONDITION,
    "ConditioningConcat": Role.CONDITION,
    "ConditioningAverage": Role.CONDITION,
    "InpaintModelConditioning": Role.CONDITION,
    # 采样辅助（guider / scheduler / noise / sigmas）
    "ModelSamplingAuraFlow": Role.GUIDER,
    "CFGGuider": Role.GUIDER,
    "BasicGuider": Role.GUIDER,
    "DualCFGGuider": Role.GUIDER,
    "Flux2Scheduler": Role.SCHEDULER,
    "BasicScheduler": Role.SCHEDULER,
    "KarrasScheduler": Role.SCHEDULER,
    "ExponentialScheduler": Role.SCHEDULER,
    "SDTurboScheduler": Role.SCHEDULER,
    "VPScheduler": Role.SCHEDULER,
    "RandomNoise": Role.NOISE,
    "ManualSigmas": Role.SIGMAS,
    # latent
    "EmptyLatentImage": Role.LATENT,
    "EmptyFlux2LatentImage": Role.LATENT,
    "EmptySD3LatentImage": Role.LATENT,
    "EmptySDXLImageLatent": Role.LATENT,
    # VAE 编解码
    "VAEEncode": Role.VAE_ENCODE,
    "VAEEncodeForInpaint": Role.VAE_ENCODE,
    "VAEDecode": Role.VAE_DECODE,
    "VAEDecodeTiled": Role.VAE_DECODE,
    # 输出
    "SaveImage": Role.OUTPUT_IMAGE,
    "PreviewImage": Role.OUTPUT_IMAGE,
    "PreviewAny": Role.OUTPUT_IMAGE,
    "ImageAndMaskPreview": Role.OUTPUT_IMAGE,
    # 输入 / 透传
    "LoadImage": Role.PASSTHROUGH,
    "Note": Role.PASSTHROUGH,
    "MarkdownNote": Role.PASSTHROUGH,
    "Label (rgthree)": Role.PASSTHROUGH,
}

# 前缀匹配：class_type 以某前缀开头 -> Role
PREFIX: List[Tuple[str, Role]] = [
    ("LayerUtility:", Role.PASSTHROUGH),
    ("LayerColor:", Role.PASSTHROUGH),
    ("LayerMask:", Role.PASSTHROUGH),
    ("LayerFilter:", Role.PASSTHROUGH),
]

# 正则匹配：按序尝试，首个命中即返回
REGEX: List[Tuple[str, Role]] = [
    (r"^Power\s+Lora\s+Loader", Role.LORA),
    (r".*LoRA.*Loader.*", Role.LORA),
    (r".*Upscale.*", Role.PASSTHROUGH),
    (r"^LTXV", Role.UNKNOWN),  # 视频域，M1 不深入
    (r"^VHS_", Role.UNKNOWN),  # VideoHelperSuite，视频域
    (r"^RunningHub_", Role.UNKNOWN),  # 音频/语音域
]


def classify(class_type: str) -> Role:
    """按 精确 -> 前缀 -> 正则 顺序解析节点角色，未命中返回 UNKNOWN。"""
    if not isinstance(class_type, str):
        return Role.UNKNOWN
    if class_type in EXACT:
        return EXACT[class_type]
    for prefix, role in PREFIX:
        if class_type.startswith(prefix):
            return role
    for pattern, role in REGEX:
        if re.match(pattern, class_type):
            return role
    return Role.UNKNOWN
