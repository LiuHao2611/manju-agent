"""架构档案 Arch Profiles（Layer 2 的匹配依据）。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 2：
    签名匹配架构档案，图像域首批：lumina2_t2i / flux2_t2i / sd15_t2i
    （unet_upscale / inpaint 属 M2，此处仅占位）。

每个档案：
    - "features"：用于匹配的签名特征（class_type 集合 + 可选参数约束）。
    - "inject"：意图注入策略（供 intent_injector.py 使用）——
        {目标角色: {意图字段 -> 该节点 input 字段名}}。
        lumina2/sd15 用 KSampler 直写；flux2 用 RandomNoise.seed +
        Flux2Scheduler.steps + CFGGuider.cfg 分写。
"""

from __future__ import annotations

# 匹配顺序：flux2 更特化优先，sd15 最通用兜底
MATCH_ORDER = ["flux2_t2i", "lumina2_t2i", "sd15_t2i"]

ARCH_PROFILES: dict = {
    "lumina2_t2i": {
        "features": {
            "sampler": ["KSampler"],
            "model_loader": ["UNETLoader"],
            "clip_loader_type": ["lumina2"],
            "guider": ["ModelSamplingAuraFlow"],
            "zero_out": True,
        },
        "inject": {
            "sampler": {"seed": "seed", "steps": "steps", "cfg": "cfg"},
        },
    },
    "flux2_t2i": {
        "features": {
            "sampler": ["SamplerCustomAdvanced"],
            "model_loader": ["UNETLoader"],
            "clip_loader_type": ["flux2"],
            "guider": ["CFGGuider"],
            "scheduler": ["Flux2Scheduler"],
            "noise": ["RandomNoise"],
        },
        "inject": {
            "noise": {"seed": "noise_seed"},
            "scheduler": {"steps": "steps"},
            "guider": {"cfg": "cfg"},
        },
    },
    "sd15_t2i": {
        "features": {
            "sampler": ["KSampler"],
            "model_loader": ["CheckpointLoaderSimple"],
        },
        "inject": {
            "sampler": {"seed": "seed", "steps": "steps", "cfg": "cfg"},
        },
    },
    # ---- M2 占位（本里程碑不参与匹配）----
    "unet_upscale": {
        "features": {"sampler": ["KSampler"], "has_upscale": ["UltimateSDUpscale"]},
        "inject": {},
    },
    "inpaint": {
        "features": {
            "sampler": ["KSampler"],
            "has_inpaint": ["InpaintCropImproved", "InpaintModelConditioning"],
        },
        "inject": {},
    },
}


def get_profile(name: str) -> dict:
    return ARCH_PROFILES.get(name, {})
