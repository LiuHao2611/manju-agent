# -*- coding: utf-8 -*-
"""验证 comfy_env.discover_weight 对显式配置的权重文件做存在性校验，
以及 user_templates.list_user_templates 返回 enriched 字段供前端展示。

目标：把「配置了一个不存在的 checkpoint」从含糊的 ComfyUI 400
提前为清晰的「本地配置指定的 checkpoint 不存在：xxx / 当前可用：yyy」。
"""
import os
import sys
import json
import tempfile

import pytest
from unittest import mock

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, _SERVER)

import comfy_env
import features.user_templates as user_templates


def _make_root(tmp_path, subdir="checkpoints"):
    root = tmp_path / "comfy"
    (root / "models" / subdir).mkdir(parents=True)
    return root


# ------------------------------------------------------------------ discover_weight

def test_discover_weight_explicit_exists(tmp_path):
    root = _make_root(tmp_path)
    (root / "models" / "checkpoints" / "real_model.safetensors").write_text("x")
    with mock.patch("comfy_env.get_comfy_root", return_value=str(root)):
        got = comfy_env.discover_weight(
            "checkpoints", ["*.safetensors"], explicit="real_model.safetensors"
        )
    assert got == "real_model.safetensors"


def test_discover_weight_explicit_missing_clear_error(tmp_path):
    root = _make_root(tmp_path)
    (root / "models" / "checkpoints" / "v1-5-pruned-emaonly.safetensors").write_text("x")
    with mock.patch("comfy_env.get_comfy_root", return_value=str(root)):
        with pytest.raises(RuntimeError) as exc_info:
            comfy_env.discover_weight(
                "checkpoints", ["*.safetensors"], explicit="Realistic_Vision_V6.0_NV_B1_fp16.safetensors"
            )
    msg = str(exc_info.value)
    assert "不存在" in msg
    assert "models/checkpoints" in msg
    assert "v1-5-pruned-emaonly.safetensors" in msg
    assert "设置" in msg
    assert "Realistic_Vision_V6.0_NV_B1_fp16.safetensors" in msg


def test_discover_weight_explicit_subdir_match(tmp_path):
    """ComfyUI 允许 checkpoints 放在子目录，显式只给 basename 也应能命中。"""
    root = _make_root(tmp_path)
    sub = root / "models" / "checkpoints" / "SD15"
    sub.mkdir(parents=True)
    (sub / "sub_model.safetensors").write_text("x")
    with mock.patch("comfy_env.get_comfy_root", return_value=str(root)):
        got = comfy_env.discover_weight(
            "checkpoints", ["*.safetensors"], explicit="sub_model.safetensors"
        )
    assert got == "sub_model.safetensors"


def test_discover_weight_auto_scan_and_prefer(tmp_path):
    root = _make_root(tmp_path)
    (root / "models" / "checkpoints" / "zzz.safetensors").write_text("x")
    (root / "models" / "checkpoints" / "realistic.safetensors").write_text("x")
    with mock.patch("comfy_env.get_comfy_root", return_value=str(root)):
        # 无 prefer：字母序
        assert comfy_env.discover_weight("checkpoints", ["*.safetensors"]) == "realistic.safetensors"
        # 有 prefer：命中项提前
        assert comfy_env.discover_weight(
            "checkpoints", ["*.safetensors"], prefer=["*zzz*"]
        ) == "zzz.safetensors"


def test_discover_weight_skips_placeholder_files(tmp_path):
    root = _make_root(tmp_path)
    (root / "models" / "checkpoints" / "put_checkpoints_here").write_text("x")
    with mock.patch("comfy_env.get_comfy_root", return_value=str(root)):
        with pytest.raises(RuntimeError) as exc_info:
            comfy_env.discover_weight("checkpoints", ["*"])
    msg = str(exc_info.value)
    assert "缺少" in msg


# ------------------------------------------------------------------ list_user_templates

def test_list_user_templates_returns_enriched_fields(tmp_path):
    """前端模板卡片需要 class_types、placeholder_schema、usable_by_director 等字段。"""
    template_dir = tmp_path / "user_custom"
    template_dir.mkdir(parents=True)
    data = {
        "template_id": "shot_txt2img",
        "semantic_nodes": {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{checkpoint}}"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{positive_prompt}}", "clip": ["1", 1]}},
        },
        "placeholder_schema": {
            "checkpoint": {"type": "string", "required": True, "description": "主模型"},
            "positive_prompt": {"type": "string", "required": True, "description": "正向提示词"},
        },
    }
    (template_dir / "shot_txt2img.json").write_text(json.dumps(data), encoding="utf-8")

    with mock.patch("features.user_templates._USER_CUSTOM_DIR", str(template_dir)):
        tpls = user_templates.list_user_templates()

    assert len(tpls) == 1
    t = tpls[0]
    assert t["template_id"] == "shot_txt2img"
    assert t["node_count"] == 2
    assert set(t["placeholders"]) == {"checkpoint", "positive_prompt"}
    assert t["placeholder_schema"]["checkpoint"]["type"] == "string"
    assert set(t["class_types"]) == {"CheckpointLoaderSimple", "CLIPTextEncode"}
    assert isinstance(t["usable_by_director"], bool)
    assert "path" in t
