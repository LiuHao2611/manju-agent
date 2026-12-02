# -*- coding: utf-8 -*-
"""全五阶段业务连贯性 · 数据完整性契约引擎（设计文档 §3 / §3.4 / 状态机）。

单一事实来源（single source of truth）：
- ``REQUIRED_FIELDS``：每个契约类型的必填逻辑字段（严格按设计文档 §3.1/§3.2/§3.3）。
- ``validate_produce`` / ``validate_consum``：产出校验 / 消费校验，返回结构化缺失清单。
- ``can_transition``：``draft -> ready -> consumed`` 状态机，禁止半成品流转 / ready 前被消费。

设计原则（无创性 / 可机器验证）：
- 纯函数、零外部依赖（仅标准库），可被 pytest 直接 import 运行（机器判定铁律 §0.3）。
- 不修改任何既有表 / 端点；仅作为「校验旁路」被 facade 端点与前端调用。
- 逻辑字段到实际 DB 列的映射在 ``FIELD_ALIASES`` / ``build_asset_contract_data`` 中声明，
  兼容现有 schema（如资产完整提示词在 ``assets.prompt`` 或沿用 ``assets.description``）。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "ContractType", "Level", "ValidationResult",
    "REQUIRED_FIELDS", "FIELD_ALIASES", "CONSUME_READY_STATUS",
    "validate_produce", "validate_consum", "can_transition", "evaluate_status",
    "build_asset_contract_data",
]


# ---------------------------------------------------------------------------
# 契约类型
# ---------------------------------------------------------------------------
class ContractType:
    ASSET_ROLE = "asset_role"
    ASSET_SCENE = "asset_scene"
    ASSET_PROP = "asset_prop"
    SHOT = "shot"
    SEGMENT = "segment"
    GENERATION_TASK = "generation_task"


# ---------------------------------------------------------------------------
# 字段要求级别
#   REQUIRED         : 必须存在且非空（None / "" / [] / {} 视为缺失）
#   REQUIRED_PRESENT : key 必须存在（允许空值，如 asset_refs 无匹配时可为空数组）
#   CONDITIONAL      : 满足条件时才必填（见 CONDITIONAL_RULES）
# ---------------------------------------------------------------------------
class Level:
    REQUIRED = "required"
    REQUIRED_PRESENT = "required_present"
    CONDITIONAL = "conditional"


# ---------------------------------------------------------------------------
# 必填字段注册表（设计文档 §3.1 / §3.2 / §3.3 逐字段）
# 每个字段用 (logical_name, level) 表示；嵌套用 "parent.child" dotted 路径。
# ---------------------------------------------------------------------------
REQUIRED_FIELDS: Dict[str, List[Tuple[str, str]]] = {
    ContractType.ASSET_ROLE: [
        ("asset_id", Level.REQUIRED),
        ("name", Level.REQUIRED),
        ("type", Level.REQUIRED),
        ("role_type", Level.REQUIRED),
        ("prompt", Level.REQUIRED),
        ("identity_card.outfit", Level.REQUIRED),
        ("identity_card.hairstyle", Level.REQUIRED),
        ("identity_card.body_type", Level.REQUIRED),
        ("identity_card.consistency_sentence", Level.REQUIRED),
        ("face_vector", Level.REQUIRED),
        ("reference_set.standard_portrait", Level.REQUIRED),
        ("reference_set.poses", Level.REQUIRED),
    ],
    ContractType.ASSET_SCENE: [
        ("asset_id", Level.REQUIRED),
        ("name", Level.REQUIRED),
        ("type", Level.REQUIRED),
        ("prompt", Level.REQUIRED),
        ("reference_image", Level.REQUIRED),
    ],
    ContractType.ASSET_PROP: [
        ("asset_id", Level.REQUIRED),
        ("name", Level.REQUIRED),
        ("type", Level.REQUIRED),
        ("prompt", Level.REQUIRED),
        ("reference_image", Level.REQUIRED),
    ],
    ContractType.SHOT: [
        ("shot_id", Level.REQUIRED),
        ("segment_id", Level.REQUIRED),
        ("index", Level.REQUIRED),
        ("duration", Level.REQUIRED),
        ("description", Level.REQUIRED),
        ("action", Level.REQUIRED),
        ("camera.movement", Level.REQUIRED),
        ("camera.shot_type", Level.REQUIRED),
        ("camera.angle", Level.REQUIRED),
        ("spatial", Level.CONDITIONAL),                 # 多人分镜必填（见 CONDITIONAL_RULES）
        ("style", Level.REQUIRED),
        ("asset_refs", Level.REQUIRED_PRESENT),         # 字段须存在；无匹配可空数组
    ],
    ContractType.SEGMENT: [
        ("segment_id", Level.REQUIRED),
        ("shots", Level.REQUIRED),                      # ready 分镜数组（非空）
        ("duration", Level.REQUIRED),
        ("seed", Level.REQUIRED),
        ("status", Level.REQUIRED),
    ],
    ContractType.GENERATION_TASK: [
        ("task_id", Level.REQUIRED),
        ("segment_id", Level.REQUIRED),
        ("result_url", Level.REQUIRED),                 # 成功时必填
        ("status", Level.REQUIRED),
        ("progress", Level.REQUIRED),
        ("quality.motion_score", Level.REQUIRED),
        ("quality.qc_passed", Level.REQUIRED),
    ],
}

# 逻辑字段 → 实际 DB 列 的别名（兼容现有 schema，避免回归）。
# 顶层字段名映射到一组候选列，任一非空即视为满足。
FIELD_ALIASES: Dict[str, List[str]] = {
    "prompt": ["prompt", "description"],        # 资产完整提示词：优先 prompt 列，回退 description
    "reference_image": ["reference_image", "cover_url", "cover_path"],
}

# 条件必填规则：field -> 触发条件键（data[trigger] 为真时该字段转 REQUIRED）
CONDITIONAL_RULES: Dict[str, str] = {
    "spatial": "multi_role",   # data["multi_role"] 为真 → 多人分镜，spatial 必填
}

# 消费门槛：下阶段只允许消费处于该状态的产出（禁止 ready 前被消费）
CONSUME_READY_STATUS: Dict[str, str] = {
    ContractType.ASSET_ROLE: "ready",
    ContractType.ASSET_SCENE: "ready",
    ContractType.ASSET_PROP: "ready",
    ContractType.SHOT: "ready",
    ContractType.SEGMENT: "ready",
    ContractType.GENERATION_TASK: "succeeded",
}


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
_MISSING = object()


def _empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ""
    if isinstance(v, (list, dict, tuple, set)):
        return len(v) == 0
    return False


def _get_path(data: dict, path: str) -> Any:
    """支持 dotted 路径；缺失返回 _MISSING。"""
    cur: Any = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def _field_present(data: dict, path: str) -> bool:
    if "." not in path:
        aliases = FIELD_ALIASES.get(path)
        if aliases:
            return any((a in data) for a in aliases)
    return _get_path(data, path) is not _MISSING


def _field_satisfied(data: dict, path: str) -> bool:
    # 顶层字段解析别名
    if "." not in path:
        aliases = FIELD_ALIASES.get(path)
        if aliases:
            return any(not _empty(data.get(a)) for a in aliases)
    val = _get_path(data, path)
    if val is _MISSING:
        return False
    return not _empty(val)


def _conditional_active(field: str, data: dict) -> bool:
    trigger = CONDITIONAL_RULES.get(field)
    if not trigger:
        return False
    return bool(data.get(trigger))


# ---------------------------------------------------------------------------
# 校验结果
# ---------------------------------------------------------------------------
class ValidationResult:
    def __init__(self, contract_type: str, missing: List[str]):
        self.contract_type = contract_type
        self.missing = missing

    @property
    def ok(self) -> bool:
        return len(self.missing) == 0

    @property
    def blocked(self) -> bool:
        """消费校验语义：存在缺失 / 状态门槛不满足 → 拦截。"""
        return not self.ok

    def to_dict(self) -> Dict[str, Any]:
        return {"contract_type": self.contract_type, "ok": self.ok, "missing": self.missing}

    def __repr__(self) -> str:  # pragma: no cover
        return "ValidationResult(%s, ok=%s, missing=%s)" % (self.contract_type, self.ok, self.missing)


# ---------------------------------------------------------------------------
# 对外 API
# ---------------------------------------------------------------------------
def validate_produce(contract_type: str, data: dict) -> ValidationResult:
    """产出校验：保存前逐字段检查必填（缺失/空/空串/空数组 → 记录缺失清单）。

    全满足 → ok=True（可标 ready）；否则 ok=False + missing 清单（应置 draft + operation_logs）。
    """
    specs = REQUIRED_FIELDS.get(contract_type)
    if specs is None:
        raise ValueError("unknown contract_type: %s" % contract_type)
    data = data or {}
    missing: List[str] = []
    for path, level in specs:
        if level == Level.CONDITIONAL:
            if not _conditional_active(path, data):
                continue
            level = Level.REQUIRED  # 条件激活 → 按 REQUIRED 处理
        if level == Level.REQUIRED_PRESENT:
            if not _field_present(data, path):
                missing.append(path)
        else:  # REQUIRED
            if not _field_satisfied(data, path):
                missing.append(path)
    return ValidationResult(contract_type, missing)


def validate_consum(contract_type: str, data: dict) -> ValidationResult:
    """消费校验：下阶段读取时检查字段完整性 + 状态门槛。

    缺失字段 → 拦截 + 悬浮球提示；status 非就绪（如 draft）→ 拦截（禁止半成品流转）。
    """
    res = validate_produce(contract_type, data)
    ready_status = CONSUME_READY_STATUS.get(contract_type)
    if ready_status is not None:
        cur = _get_path(data, "status")
        if cur is _MISSING or cur != ready_status:
            res.missing.append("status(requires:%s,got:%s)" % (ready_status, cur))
    return res


# 允许的状态转移（覆盖真实 schema 枚举 + 文档 draft→ready→consumed 不变式）
_ALLOWED: Dict[str, List[str]] = {
    "draft": ["ready", "review", "failed"],
    "review": ["ready", "failed", "draft"],
    "ready": ["consumed", "draft", "failed"],
    "consumed": [],                                  # 终态
    "failed": ["draft"],
    "saved": ["ready", "generating", "failed", "draft"],
    "generating": ["succeeded", "failed", "cancelled"],
    "succeeded": ["consumed", "failed"],
    "cancelled": ["draft"],
    "queued": ["running", "failed", "cancelled"],
    "running": ["succeeded", "failed", "retrying", "cancelled"],
    "retrying": ["running", "succeeded", "failed"],
}


def can_transition(current: str, target: str) -> bool:
    """状态机：仅 ready 可转入 consumed；draft 不可跳至 consumed；未知态禁止转移。"""
    if current == target:
        return True
    allowed = _ALLOWED.get(current)
    if allowed is None:
        return False  # 未知当前态，禁止（防半成品）
    return target in allowed


def evaluate_status(contract_type: str, data: dict) -> str:
    """便捷：产出校验通过 → 'ready'，否则 'draft'。"""
    return "ready" if validate_produce(contract_type, data).ok else "draft"


def build_asset_contract_data(asset_row: Any, identity_card: Optional[dict] = None,
                              reference_set: Optional[dict] = None,
                              face_vector_present: bool = False) -> dict:
    """把 DB assets 行（+ 关联子表）规整为 asset_role/scene/prop 的逻辑契约数据。

    asset_row        : sqlite3.Row 或 dict（assets 表）
    identity_card    : dict 含 outfit/hairstyle/body_type/consistency_sentence（P1 身份卡）
    reference_set    : dict 含 standard_portrait / poses（list）
    face_vector_present: 是否已提取 512 维向量
    """
    row = dict(asset_row) if not isinstance(asset_row, dict) else asset_row
    t = row.get("type")
    data: Dict[str, Any] = {
        "asset_id": row.get("asset_id"),
        "name": row.get("name"),
        "type": t,
        "prompt": row.get("prompt") or row.get("description"),
        "description": row.get("description"),
        "reference_image": row.get("reference_image") or row.get("cover_url") or row.get("cover_path"),
    }
    if t == "role":
        ic = identity_card or {}
        data["role_type"] = row.get("role_type")
        data["identity_card"] = {
            "outfit": ic.get("outfit") or row.get("outfit"),
            "hairstyle": ic.get("hairstyle") or row.get("hairstyle"),
            "body_type": ic.get("body_type") or row.get("body_type"),
            "consistency_sentence": ic.get("consistency_sentence") or row.get("consistency_sentence"),
        }
        data["face_vector"] = True if face_vector_present else (row.get("face_vector") or None)
        rs = reference_set or {}
        data["reference_set"] = {
            "standard_portrait": rs.get("standard_portrait") or row.get("standard_portrait"),
            "poses": rs.get("poses") or [],
        }
    return data
