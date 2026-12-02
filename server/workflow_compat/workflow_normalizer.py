"""Layer 0 — 格式归一化 Normalizer（通用 ComfyUI 工作流兼容层）。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 0：
    - 输入：UI 导出格式 或 API 格式，自动判别（顶层有 nodes[] + links[] -> UI）。
    - 输出：统一 IR = {node_id: {class_type, inputs}}（即 API prompt 格式）。
    - 幂等：API 格式输入 -> 原样返回（仅校验结构）。
    - 验证：黄金对 round-trip（基础文生图-非api.json <=> 基础文生图unet.json）。

转换算法（设计文档 §3 Layer 0 + §2.3 三条规律）：
    1. 建 links 索引：link_id -> [from_node, from_slot, to_node, to_slot, type]。
    2. 对每个节点：node_id = str(id)，class_type = type。
    3. 对每个 inputs[] 项：有 link -> inputs[name] = [from, slot]。
    4. 用 schema 把 widgets_values 顺序映射回 input 名；已被 link 覆盖的 widget 跳过。
    5. 未知节点（无 schema）：只转 link，widgets_values 落 _widgets_values，记入 unmapped。

铁律 11：widget 字段名绝不凭记忆臆造，查不到 schema 就降级 + 标记，绝不硬猜拼写。
"""

from __future__ import annotations

import copy
from typing import Dict, List, Tuple

from .schema_registry import get_schema


def is_ui_format(workflow) -> bool:
    """判别是否为 UI 导出格式：顶层含 nodes 数组 + links 数组。"""
    return (
        isinstance(workflow, dict)
        and isinstance(workflow.get("nodes"), list)
        and isinstance(workflow.get("links"), list)
    )


def is_api_format(workflow) -> bool:
    """判别是否为 API 格式：顶层 dict，值含 class_type，且无 nodes/links 数组。"""
    if not isinstance(workflow, dict):
        return False
    if "nodes" in workflow or "links" in workflow:
        return False
    values = [v for v in workflow.values() if isinstance(v, dict)]
    return bool(values) and all("class_type" in v for v in values)


def normalize(workflow) -> dict:
    """归一化入口：UI -> API IR；API -> 幂等原样返回（深拷贝）。"""
    if is_ui_format(workflow):
        ir, _unmapped = _ui_to_api(workflow)
        return ir
    return _validate_api(workflow)


def normalize_with_report(workflow) -> Tuple[dict, List[str]]:
    """归一化并返回 (IR, unmapped 节点 ID 列表)，供「全目录不崩」测试检查降级报告。"""
    if is_ui_format(workflow):
        return _ui_to_api(workflow)
    return _validate_api(workflow), []


# ---------------------------------------------------------------------------
# 内部实现
# ---------------------------------------------------------------------------

def _validate_api(workflow) -> dict:
    """API 格式：仅校验结构并深拷贝原样返回（幂等）。"""
    if isinstance(workflow, dict):
        return copy.deepcopy(workflow)
    raise ValueError(f"normalizer 无法识别的输入类型: {type(workflow)!r}")


def _build_link_index(wf: dict) -> Dict[int, tuple]:
    """links 数组 -> link_id -> (from_node, from_slot, to_node, to_slot, type)。

    UI links 元素形如 [link_id, from_node, from_slot, to_node, to_slot, type]。
    长度不足 6 的异常项跳过（容错，保证不崩）。
    """
    index: Dict[int, tuple] = {}
    for link in wf.get("links", []) or []:
        if not isinstance(link, (list, tuple)) or len(link) < 6:
            continue
        lid = link[0]
        index[lid] = (link[1], link[2], link[3], link[4], link[5])
    return index


def _ui_to_api(wf: dict) -> Tuple[dict, List[str]]:
    """UI 导出格式 -> 统一 API IR。"""
    link_index = _build_link_index(wf)
    result: Dict[str, dict] = {}
    unmapped: List[str] = []

    for idx, node in enumerate(wf.get("nodes", []) or []):
        if not isinstance(node, dict):
            continue

        node_id = str(node.get("id", idx))
        class_type = node.get("type")
        if class_type is None:
            # 无 type 的节点（异常数据），透传原样并标记
            result[node_id] = {"class_type": None, "inputs": {}, "_widgets_values": node}
            unmapped.append(node_id)
            continue

        inputs: dict = {}

        # 1) link 型输入：inputs[] 中带 link 的项 -> [from, slot]
        for inp in node.get("inputs", []) or []:
            if not isinstance(inp, dict):
                continue
            name = inp.get("name")
            link = inp.get("link")
            if name is None or link is None:
                continue
            if link in link_index:
                from_node, from_slot = link_index[link][0], link_index[link][1]
                inputs[name] = [str(from_node), from_slot]

        # 2) widget 型输入：widgets_values 顺序 -> 字段名（靠 schema 还原）
        widgets_values = node.get("widgets_values") or []
        schema = get_schema(class_type)
        if schema is not None:
            widget_names = schema.get("widgets", [])
            hidden = set(schema.get("hidden", set()))
            for i, val in enumerate(widgets_values):
                if i >= len(widget_names):
                    # 多余 widget（UI-only 控件，如 Seed(rgthree) 后 3 个），丢弃
                    break
                field = widget_names[i]
                if field in hidden:
                    continue
                if field in inputs:
                    # 规律 2：可连接 widget 被 link 覆盖时，link 优先
                    continue
                inputs[field] = val
        else:
            # 规律：无 schema -> 降级，只转 link，widgets_values 原样保留，不硬猜
            if widgets_values:
                inputs["_widgets_values"] = widgets_values
            unmapped.append(node_id)

        entry: dict = {"class_type": class_type, "inputs": inputs}
        title = node.get("title")
        if title:
            entry["_meta"] = {"title": title}
        result[node_id] = entry

    return result, unmapped
