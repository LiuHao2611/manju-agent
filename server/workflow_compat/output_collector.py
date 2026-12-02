"""Layer 4 — 输出取回 Collector。

设计文档《通用 ComfyUI 工作流兼容层设计》§3 Layer 4：
    图像域：识别 SaveImage / PreviewImage（PreviewImage 自动补挂 SaveImage），
    从 /history 取回输出图路径。视频/音频域后续里程碑接入。

M1 提供：输出节点识别 + PreviewImage 补挂 SaveImage 判定。
真实 /history 取回在 M3 接入 layer0/comfyui_service.py 提交链路后实现。
"""

from __future__ import annotations

from typing import Dict, List

from .node_roles import Role, classify


def find_output_nodes(workflow_ir: Dict[str, dict]) -> List[str]:
    """返回所有输出图像节点（SaveImage / PreviewImage / PreviewAny）id 列表。"""
    return [
        str(nid)
        for nid, node in workflow_ir.items()
        if isinstance(node, dict) and classify(node.get("class_type")) == Role.OUTPUT_IMAGE
    ]


def find_save_image_nodes(workflow_ir: Dict[str, dict]) -> List[str]:
    """返回真正落盘节点（SaveImage）id 列表。"""
    return [
        str(nid)
        for nid, node in workflow_ir.items()
        if isinstance(node, dict) and node.get("class_type") == "SaveImage"
    ]


def find_preview_only_nodes(workflow_ir: Dict[str, dict]) -> List[str]:
    """返回仅有 PreviewImage/PreviewAny 而无 SaveImage 的节点（需补挂 SaveImage）。"""
    save_nodes = set(find_save_image_nodes(workflow_ir))
    return [
        nid
        for nid in find_output_nodes(workflow_ir)
        if nid not in save_nodes
    ]
