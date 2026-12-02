"""通用 ComfyUI 工作流兼容层（图像域 · M1）。

五层架构（设计文档《通用 ComfyUI 工作流兼容层设计》§3）：
    Layer 0 Normalizer     workflow_normalizer.py    UI/API -> 统一 IR
    Layer 1 Role Registry  node_roles.py             节点角色识别
    Layer 2 Probe          architecture_probe.py     架构签名 + 档案匹配
    Layer 3 Injector       intent_injector.py        意图注入
    Layer 4 Collector      output_collector.py       输出识别 / 取回
    辅助                    schema_registry.py       离线 widget->input schema
                            arch_profiles.py         架构档案
"""

from .workflow_normalizer import (
    normalize,
    normalize_with_report,
    is_ui_format,
    is_api_format,
)
from .node_roles import Role, classify
from .architecture_probe import probe
from .intent_injector import inject
from .output_collector import (
    find_output_nodes,
    find_save_image_nodes,
    find_preview_only_nodes,
)

__all__ = [
    "normalize",
    "normalize_with_report",
    "is_ui_format",
    "is_api_format",
    "Role",
    "classify",
    "probe",
    "inject",
    "find_output_nodes",
    "find_save_image_nodes",
    "find_preview_only_nodes",
]
