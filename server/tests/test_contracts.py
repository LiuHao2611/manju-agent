# -*- coding: utf-8 -*-
"""全五阶段业务连贯性 · 数据完整性契约引擎（server/contracts.py）机器判定测试。

对应设计文档 §3.1/§3.2/§3.3（逐字段契约）、§3.4（产出/消费校验 + 状态机）、§7（DB 迁移）。
运行：server/.venv/Scripts/python.exe -m pytest server/tests/test_contracts.py -v
要求：全部 assert 通过 + 退出码 0（机器判定铁律 §0.3）。
"""
import os
import sys

import pytest

from contracts import (
    ContractType,
    validate_produce,
    validate_consum,
    can_transition,
    evaluate_status,
    build_asset_contract_data,
)


# ---------------------------------------------------------------------------
#  fixtures：各契约类型的「完整」样例数据
# ---------------------------------------------------------------------------
ROLE_OK = {
    "asset_id": "a1", "name": "张三", "type": "role", "role_type": "protagonist",
    "prompt": "完整提示词:外貌+服装+发型+体型+气质",
    "identity_card": {"outfit": "西装", "hairstyle": "短发", "body_type": "中等",
                      "consistency_sentence": "一致句"},
    "face_vector": "512vec",
    "reference_set": {"standard_portrait": "p.png", "poses": ["1", "2", "3", "4"]},
}

SCENE_OK = {
    "asset_id": "s1", "name": "客厅", "type": "scene",
    "prompt": "空间布局+氛围+光线+时代+风格",
    "reference_image": "scene.png",
}

PROP_OK = {
    "asset_id": "p1", "name": "咖啡杯", "type": "prop",
    "prompt": "外观+材质+用途+关键性",
    "reference_image": "prop.png",
}

SHOT_OK = {
    "shot_id": "sh1", "segment_id": "seg1", "index": 0, "duration": 4,
    "description": "画面描述", "action": "动作描述",
    "camera": {"movement": "pan", "shot_type": "medium", "angle": "eye"},
    "style": "风格锚点", "asset_refs": [],
}

SEGMENT_OK = {
    "segment_id": "seg1", "shots": [SHOT_OK], "duration": 12,
    "seed": 12345, "status": "ready",
}

GEN_TASK_OK = {
    "task_id": "t1", "segment_id": "seg1", "result_url": "v.mp4",
    "status": "succeeded", "progress": 1.0,
    "quality": {"motion_score": 0.9, "qc_passed": True},
}


# ---------------------------------------------------------------------------
# 1. 产出校验：完整数据应通过
# ---------------------------------------------------------------------------
def test_asset_role_produce_complete():
    res = validate_produce(ContractType.ASSET_ROLE, ROLE_OK)
    assert res.ok is True
    assert res.missing == []


def test_asset_scene_produce_complete():
    assert validate_produce(ContractType.ASSET_SCENE, SCENE_OK).ok is True


def test_asset_prop_produce_complete():
    assert validate_produce(ContractType.ASSET_PROP, PROP_OK).ok is True


def test_shot_produce_complete():
    assert validate_produce(ContractType.SHOT, SHOT_OK).ok is True


def test_segment_produce_complete():
    assert validate_produce(ContractType.SEGMENT, SEGMENT_OK).ok is True


def test_generation_task_produce_complete():
    assert validate_produce(ContractType.GENERATION_TASK, GEN_TASK_OK).ok is True


# ---------------------------------------------------------------------------
# 2. 产出校验：缺失字段应被捕获（缺失清单）
# ---------------------------------------------------------------------------
def test_asset_role_missing_prompt():
    d = dict(ROLE_OK); d.pop("prompt")
    res = validate_produce(ContractType.ASSET_ROLE, d)
    assert res.ok is False
    assert "prompt" in res.missing


def test_asset_role_missing_identity_fields():
    d = dict(ROLE_OK)
    d["identity_card"] = {k: "" for k in ROLE_OK["identity_card"]}  # 全空
    res = validate_produce(ContractType.ASSET_ROLE, d)
    assert res.ok is False
    assert "identity_card.outfit" in res.missing
    assert "identity_card.consistency_sentence" in res.missing


def test_asset_role_missing_face_vector():
    d = dict(ROLE_OK); d.pop("face_vector")
    res = validate_produce(ContractType.ASSET_ROLE, d)
    assert "face_vector" in res.missing


def test_asset_role_missing_reference_poses():
    d = dict(ROLE_OK)
    d["reference_set"] = {"standard_portrait": "p.png", "poses": []}  # 空 poses
    res = validate_produce(ContractType.ASSET_ROLE, d)
    assert "reference_set.poses" in res.missing


def test_scene_missing_reference_image():
    d = dict(SCENE_OK); d.pop("reference_image")
    res = validate_produce(ContractType.ASSET_SCENE, d)
    assert "reference_image" in res.missing


def test_shot_missing_camera_fields():
    d = dict(SHOT_OK)
    d["camera"] = {"movement": "pan"}  # 缺 shot_type / angle
    res = validate_produce(ContractType.SHOT, d)
    assert "camera.shot_type" in res.missing
    assert "camera.angle" in res.missing


def test_shot_asset_refs_present_but_empty_ok():
    # asset_refs 为 REQUIRED_PRESENT：key 存在（即便空数组，无匹配）即满足
    d = dict(SHOT_OK); d["asset_refs"] = []
    assert validate_produce(ContractType.SHOT, d).ok is True


def test_shot_asset_refs_key_absent_missing():
    d = dict(SHOT_OK); d.pop("asset_refs")
    res = validate_produce(ContractType.SHOT, d)
    assert "asset_refs" in res.missing


# ---------------------------------------------------------------------------
# 3. 条件必填：spatial 仅多人分镜必填
# ---------------------------------------------------------------------------
def test_shot_spatial_required_when_multi_role():
    d = dict(SHOT_OK); d["multi_role"] = True; d.pop("spatial", None)
    res = validate_produce(ContractType.SHOT, d)
    assert "spatial" in res.missing


def test_shot_spatial_optional_when_single_role():
    d = dict(SHOT_OK); d["multi_role"] = False; d.pop("spatial", None)
    assert validate_produce(ContractType.SHOT, d).ok is True


def test_shot_spatial_present_ok():
    d = dict(SHOT_OK); d["multi_role"] = True; d["spatial"] = "站位蓝图"
    assert validate_produce(ContractType.SHOT, d).ok is True


# ---------------------------------------------------------------------------
# 4. 消费校验：status 门槛（禁止 ready 前被消费）
# ---------------------------------------------------------------------------
def test_consume_asset_blocks_when_draft():
    d = dict(ROLE_OK); d["status"] = "draft"
    res = validate_consum(ContractType.ASSET_ROLE, d)
    assert res.ok is False
    assert res.blocked is True
    assert any(m.startswith("status(requires:ready") for m in res.missing)


def test_consume_asset_ok_when_ready():
    d = dict(ROLE_OK); d["status"] = "ready"
    res = validate_consum(ContractType.ASSET_ROLE, d)
    assert res.ok is True
    assert res.blocked is False


def test_consume_generation_task_requires_succeeded():
    d = dict(GEN_TASK_OK); d["status"] = "running"  # 未完成
    res = validate_consum(ContractType.GENERATION_TASK, d)
    assert res.ok is False
    assert any(m.startswith("status(requires:succeeded") for m in res.missing)


def test_consume_missing_field_blocks():
    d = dict(ROLE_OK); d.pop("prompt"); d["status"] = "ready"
    res = validate_consum(ContractType.ASSET_ROLE, d)
    assert res.ok is False
    assert "prompt" in res.missing


# ---------------------------------------------------------------------------
# 5. 状态机：can_transition 不变式
# ---------------------------------------------------------------------------
def test_transition_draft_to_ready_allowed():
    assert can_transition("draft", "ready") is True


def test_transition_draft_to_consumed_forbidden():
    # 半成品不得直接被消费
    assert can_transition("draft", "consumed") is False


def test_transition_ready_to_consumed_allowed():
    assert can_transition("ready", "consumed") is True


def test_transition_consumed_terminal():
    assert can_transition("consumed", "ready") is False
    assert can_transition("consumed", "draft") is False


def test_transition_ready_to_draft_allowed_reedit():
    assert can_transition("ready", "draft") is True


def test_transition_failed_to_draft_allowed():
    assert can_transition("failed", "draft") is True


def test_transition_unknown_current_forbidden():
    assert can_transition("weird", "ready") is False


# ---------------------------------------------------------------------------
# 6. evaluate_status 便捷判定
# ---------------------------------------------------------------------------
def test_evaluate_status_ready_when_complete():
    assert evaluate_status(ContractType.ASSET_ROLE, ROLE_OK) == "ready"


def test_evaluate_status_draft_when_incomplete():
    d = dict(ROLE_OK); d.pop("prompt")
    assert evaluate_status(ContractType.ASSET_ROLE, d) == "draft"


# ---------------------------------------------------------------------------
# 7. 别名兼容：assets.prompt 缺失但 description 存在 → 视为满足（防回归）
# ---------------------------------------------------------------------------
def test_asset_prompt_alias_description():
    d = dict(ROLE_OK); d.pop("prompt"); d["description"] = "沿用 description 的完整提示词"
    res = validate_produce(ContractType.ASSET_ROLE, d)
    assert res.ok is True  # prompt 经别名 description 满足，不破坏既有资产


# ---------------------------------------------------------------------------
# 8. build_asset_contract_data：DB 行 → 逻辑契约数据（含别名/子表映射）
# ---------------------------------------------------------------------------
def test_build_asset_contract_data_role():
    row = {"asset_id": "a1", "name": "张三", "type": "role", "role_type": "protagonist",
           "description": "完整提示词", "outfit": "西装", "hairstyle": "短发",
           "body_type": "中等", "consistency_sentence": "一致句"}
    ic = {"outfit": "西装", "hairstyle": "短发", "body_type": "中等", "consistency_sentence": "一致句"}
    rs = {"standard_portrait": "p.png", "poses": ["1", "2", "3", "4"]}
    data = build_asset_contract_data(row, identity_card=ic, reference_set=rs, face_vector_present=True)
    assert data["prompt"] == "完整提示词"          # 经 description 别名解析
    assert data["face_vector"] is True             # 已提取向量
    assert data["reference_set"]["poses"] == ["1", "2", "3", "4"]
    # 经 build 后的逻辑数据应直接通过产出校验
    assert validate_produce(ContractType.ASSET_ROLE, data).ok is True


# ---------------------------------------------------------------------------
# 9. 未知契约类型必须显式报错（不静默）
# ---------------------------------------------------------------------------
def test_unknown_contract_type_raises():
    with pytest.raises(ValueError):
        validate_produce("not_a_type", {})


# ---------------------------------------------------------------------------
# 10. DB 迁移幂等补齐契约必填列（§7）
# ---------------------------------------------------------------------------
def test_migration_adds_contract_columns(tmp_path):
    import importlib
    import sqlite3

    db_file = tmp_path / "mig.db"
    os.environ["MANJU_DB_PATH"] = str(db_file)  # 隔离：不污染项目真实库
    db = importlib.import_module("db")
    # 钉死共享全局 DB_PATH（pytest-sqlite-isolation 根因 A：全量套件中其它测试
    # 可能已改写该全局，导致本测试落到错误库）。get_conn 每次按 DB_PATH 新建连接。
    db.DB_PATH = str(db_file)
    db.init_db()                                  # 创建基础表（执行 _SCHEMA）
    conn = db.get_conn()
    db._migrate(conn)                             # 应用增量列
    conn.commit()
    conn.close()

    conn = sqlite3.connect(str(db_file))
    try:
        asset_cols = {r[1] for r in conn.execute("PRAGMA table_info(assets)")}
        assert "prompt" in asset_cols, asset_cols
        proj_cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)")}
        assert "detailed_story" in proj_cols, proj_cols
        shot_cols = {r[1] for r in conn.execute("PRAGMA table_info(shots)")}
        assert "status" in shot_cols, shot_cols
        # 幂等：再跑一次不报错
        c2 = db.get_conn()
        db._migrate(c2)
        c2.commit()
        c2.close()
    finally:
        conn.close()
