"""Layer 2 — 架构探测器 Architecture Probe。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 2：
    从输出节点反向沿 inputs 拓扑遍历，生成架构签名，匹配架构档案。
    多采样器：按「距离最终输出的采样器」选主采样器（M2 细化，M1 取首个）。

输出结构：
    {
        "arch": "lumina2_t2i" | "flux2_t2i" | "sd15_t2i" | None,
        "nodes": {node_id: Role},
        "roles": {sampler / model_loader / clip_loader / vae_loader / guider /
                  scheduler / noise / positive / negative / latent},
        "outputs": [node_id, ...],
    }
"""

from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional, Set

from .arch_profiles import ARCH_PROFILES, MATCH_ORDER
from .node_roles import Role, classify


def probe(workflow_ir: dict) -> dict:
    """对统一 IR 做架构探测。"""
    ir: Dict[str, dict] = {str(k): v for k, v in workflow_ir.items() if isinstance(v, dict)}

    roles_by_id: Dict[str, Role] = {
        nid: classify(node.get("class_type")) for nid, node in ir.items()
    }

    samplers = [nid for nid, r in roles_by_id.items() if r == Role.SAMPLER]
    sampler = samplers[0] if samplers else None

    outputs = [nid for nid, r in roles_by_id.items() if r == Role.OUTPUT_IMAGE]

    if sampler is None:
        return {
            "arch": None,
            "nodes": roles_by_id,
            "roles": {},
            "outputs": outputs,
        }

    upstream = _collect_upstream(ir, sampler)

    roles: dict = {
        "sampler": sampler,
        "extra_samplers": samplers[1:],
        "model_loader": _first_role_in(ir, upstream, roles_by_id, Role.MODEL_LOADER),
        "clip_loader": _first_role_in(ir, upstream, roles_by_id, Role.CLIP_LOADER),
        "vae_loader": _first_role_in(ir, upstream, roles_by_id, Role.VAE_LOADER),
        "guider": _first_role_in(ir, upstream, roles_by_id, Role.GUIDER),
        "scheduler": _first_role_in(ir, upstream, roles_by_id, Role.SCHEDULER),
        "noise": _first_role_in(ir, upstream, roles_by_id, Role.NOISE),
        "positive": _trace_input_to_role(
            ir, sampler, ["positive", "conditioning", "cond"],
            roles_by_id, {Role.CONDITION, Role.TEXT_POS, Role.TEXT_NEG, Role.ZERO_OUT},
        ),
        "negative": _trace_input_to_role(
            ir, sampler, ["negative", "negative_conditioning"],
            roles_by_id, {Role.CONDITION, Role.TEXT_POS, Role.TEXT_NEG, Role.ZERO_OUT},
        ),
        "latent": _trace_input_to_role(
            ir, sampler, ["latent_image", "latent"],
            roles_by_id, {Role.LATENT},
        ),
    }

    arch = _match(ir, roles, roles_by_id)

    return {"arch": arch, "nodes": roles_by_id, "roles": roles, "outputs": outputs}


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------

def _collect_upstream(ir: Dict[str, dict], start_id: str, max_nodes: int = 200) -> Set[str]:
    """从 start 出发沿所有 link inputs 反向遍历，返回可达上游节点 id 集合。"""
    seen: Set[str] = set()
    queue = deque([str(start_id)])
    while queue and len(seen) < max_nodes:
        cur = queue.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        node = ir.get(cur)
        if not node:
            continue
        for val in node.get("inputs", {}).values():
            if isinstance(val, list) and len(val) >= 2 and isinstance(val[0], str):
                queue.append(val[0])
    return seen


def _first_role_in(
    ir: Dict[str, dict],
    node_ids: Set[str],
    roles_by_id: Dict[str, Role],
    role: Role,
) -> Optional[str]:
    """在 node_ids 集合里返回第一个 role 匹配的节点 id（按原始 id 排序保证稳定）。"""
    for nid in sorted(node_ids, key=lambda x: (len(x), x)):
        if roles_by_id.get(nid) == role:
            return nid
    return None


def _trace_input_to_role(
    ir: Dict[str, dict],
    start_id: str,
    input_names: List[str],
    roles_by_id: Dict[str, Role],
    stop_roles: Set[Role],
    max_depth: int = 12,
) -> Optional[str]:
    """从 start 的指定 input 出发，沿链接追踪到首个角色属于 stop_roles 的节点。"""
    cur = str(start_id)
    visited: Set[str] = set()
    for _ in range(max_depth):
        if cur in visited:
            return None
        visited.add(cur)
        node = ir.get(cur)
        if not node:
            return None
        nxt = None
        for name in input_names:
            val = node.get("inputs", {}).get(name)
            if isinstance(val, list) and len(val) >= 2 and isinstance(val[0], str):
                nxt = val[0]
                break
        if nxt is None:
            return None
        if roles_by_id.get(nxt) in stop_roles:
            return nxt
        cur = nxt
    return None


def _match(ir: Dict[str, dict], roles: dict, roles_by_id: Dict[str, Role]) -> Optional[str]:
    """按 MATCH_ORDER 顺序匹配架构档案，返回命中的档案名或 None。"""
    for name in MATCH_ORDER:
        feats = ARCH_PROFILES[name]["features"]
        if _match_features(ir, roles, feats):
            return name
    return None


def _match_features(ir: Dict[str, dict], roles: dict, feats: dict) -> bool:
    def _cls(nid) -> Optional[str]:
        node = ir.get(nid) if nid else None
        return node.get("class_type") if node else None

    for key in ("sampler", "model_loader", "guider", "scheduler", "noise"):
        if key in feats:
            if _cls(roles.get(key)) not in feats[key]:
                return False

    if "clip_loader_type" in feats:
        clip = ir.get(roles.get("clip_loader")) if roles.get("clip_loader") else None
        ctype = clip.get("inputs", {}).get("type") if clip else None
        if ctype not in feats["clip_loader_type"]:
            return False

    if feats.get("zero_out"):
        neg = ir.get(roles.get("negative")) if roles.get("negative") else None
        if neg is None or classify(neg.get("class_type")) != Role.ZERO_OUT:
            return False

    return True
