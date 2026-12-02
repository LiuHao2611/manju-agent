"""Layer 3 — 意图注入器 Intent Injector。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 3：
    按角色注入，按架构档案决定策略。
    - KSampler：直写 seed/steps/cfg/sampler_name/scheduler/denoise。
    - SamplerCustomAdvanced(Flux2)：改 RandomNoise.seed + Flux2Scheduler.steps + CFGGuider.cfg。
    - 负向零化(flow 系)：ConditioningZeroOut 不注入负向文本（识别后跳过）。

注入项：positive / negative(非零化时) / seed / steps / cfg / width / height。

inject() 对输入 IR 做深拷贝后注入，绝不修改原输入（可重复、可回滚）。
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from .arch_profiles import ARCH_PROFILES
from .architecture_probe import probe
from .node_roles import Role, classify


# intent 字段的常见别名（规范键 -> 接受的别名集合）
INTENT_ALIASES: Dict[str, tuple] = {
    "positive": ("positive", "prompt", "text"),
    "negative": ("negative", "negative_prompt"),
    "seed": ("seed",),
    "steps": ("steps",),
    "cfg": ("cfg",),
    "width": ("width",),
    "height": ("height",),
    "sampler_name": ("sampler_name", "sampler"),
    "scheduler": ("scheduler",),
    "denoise": ("denoise",),
}


def _canonical_intent(intent: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """把别名意图规整为规范键；未知键透传。"""
    if not intent:
        return {}
    canonical: Dict[str, Any] = {}
    for key, val in intent.items():
        hit = None
        for canon, aliases in INTENT_ALIASES.items():
            if key in aliases:
                hit = canon
                break
        canonical[hit if hit else key] = val
    return canonical


def inject(workflow_ir: dict, intent: Optional[Dict[str, Any]] = None) -> dict:
    """注入意图到统一 IR（深拷贝后修改），返回新 IR。"""
    ir = copy.deepcopy(workflow_ir)
    intent = _canonical_intent(intent)
    if not intent:
        return ir

    analysis = probe(ir)
    roles: dict = analysis.get("roles", {})
    arch: Optional[str] = analysis.get("arch")

    # 1) seed/steps/cfg 按架构策略分写（KSampler 直写；flux2 分写 noise/scheduler/guider）
    inject_map = ARCH_PROFILES.get(arch, {}).get("inject") if arch else None
    if not inject_map:
        inject_map = {"sampler": {"seed": "seed", "steps": "steps", "cfg": "cfg"}}
    for role_key, field_map in inject_map.items():
        target = roles.get(role_key)
        if not target or target not in ir:
            continue
        node = ir[target]
        for intent_key, input_field in field_map.items():
            val = intent.get(intent_key)
            if val is not None:
                node.setdefault("inputs", {})[input_field] = val

    # 2) sampler_name / scheduler / denoise 直写 sampler（KSampler 系）
    sampler = roles.get("sampler")
    if sampler and sampler in ir:
        node = ir[sampler]
        for intent_key in ("sampler_name", "scheduler", "denoise"):
            val = intent.get(intent_key)
            if val is not None:
                node.setdefault("inputs", {})[intent_key] = val

    # 3) 正向文本
    _inject_text(ir, roles.get("positive"), intent.get("positive"))

    # 4) 负向文本（零化节点跳过）
    _inject_text(ir, roles.get("negative"), intent.get("negative"), skip_zero_out=True)

    # 5) 尺寸 -> latent
    latent = roles.get("latent")
    if latent and latent in ir:
        node = ir[latent]
        for intent_key in ("width", "height"):
            val = intent.get(intent_key)
            if val is not None:
                node.setdefault("inputs", {})[intent_key] = val

    return ir


def _inject_text(
    ir: dict,
    node_id: Optional[str],
    text: Any,
    skip_zero_out: bool = False,
) -> None:
    """向文本编码节点注入 text；zero_out 节点（ConditioningZeroOut）不注入负向。"""
    if not node_id or text is None or node_id not in ir:
        return
    node = ir[node_id]
    if classify(node.get("class_type")) == Role.ZERO_OUT and skip_zero_out:
        return
    if "text" in node.get("inputs", {}):
        node["inputs"]["text"] = text
