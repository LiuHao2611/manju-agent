#!/usr/bin/env python3
"""导入 ComfyUI 模板 → 按模板节点/模型顺序生图 · 机器判定单测。

覆盖（需求：文生图页导入 ComfyUI 工作流模板后，按模板节点与模型顺序生图）：
1. _workflow_node_order：API 格式工作流拓扑排序，节点严格按依赖顺序
   （模型加载 → 提示词编码 → 采样 → 解码 → 保存），含环保护不崩溃。
2. _normalize_t2i_template：从工作流提取作者配置的真实采样参数
   （蒸馏模型 cfg=1 / 8 步 / 854x480），不被前端默认值(20/7.0/1024x576)覆盖。
3. _resolve_t2i_template_from_body：template_id → 规范化模板；缺失/不存在 → None；
   内联 dict → 规范化。
4. POST /api/v1/t2i/generate 携带 template_id：params 落地 template 且采用模板缺省参数
   （前端未显式指定 steps/cfg/尺寸时）。
"""
import os
import sys
import json
import tempfile

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # manju_agent/server
sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402
import pytest  # noqa: E402
from unittest import mock  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_db():
    """每个测试模块使用独立 sqlite，测试结束后清理临时库文件。"""
    db.DB_PATH = _DB
    db.init_db()
    yield
    try:
        os.remove(_DB)
    except OSError:
        pass


import ai_local  # noqa: E402
import routers  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


def _real_wf():
    """模拟用户从 ComfyUI 导出的 Z-Image-Turbo 蒸馏工作流（API 格式）。

    特征：KSampler cfg=1 / steps=8（蒸馏模型参数），EmptyLatentImage 854x480，
    依赖链 UNETLoader/CLIPLoader/VAELoader → CLIPTextEncode → KSampler → VAEDecode → SaveImage。
    """
    return {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image.safetensors"}},
        "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": "clip_l.safetensors"}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["5", 0]}},
        "8": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}", "clip": ["5", 0]}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 123, "steps": 8, "cfg": 1.0, "sampler_name": "euler",
            "scheduler": "simple", "denoise": 1.0,
            "model": ["4", 0], "positive": ["7", 0], "negative": ["8", 0],
            "latent_image": ["9", 0]}},
        "9": {"class_type": "EmptyLatentImage", "inputs": {"width": 854, "height": 480, "batch_size": 1}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["6", 0]}},
        "11": {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": "t2i"}},
    }


# ---------------------------------------------------------------------------
# 1. 节点顺序（拓扑排序）
# ---------------------------------------------------------------------------
def test_node_order_respects_dependencies():
    order = ai_local._workflow_node_order(_real_wf())
    assert set(order) == set(_real_wf().keys()), order  # 所有节点都归位
    pos = {n: i for i, n in enumerate(order)}
    # 通用断言：每个节点的依赖必须排在它前面
    for nid, node in _real_wf().items():
        for v in node.get("inputs", {}).values():
            if isinstance(v, (list, tuple)) and len(v) >= 1 and str(v[0]) in _real_wf():
                assert pos[str(v[0])] < pos[nid], (nid, v[0], order)
    # 关键链路：模型加载 < 提示词 < 采样 < 解码 < 保存
    assert pos["4"] < pos["3"] and pos["7"] < pos["3"] and pos["9"] < pos["3"], order
    assert pos["3"] < pos["10"] < pos["11"], order


def test_node_order_cycle_safe():
    wf = {
        "1": {"class_type": "A", "inputs": {"x": ["2", 0]}},
        "2": {"class_type": "B", "inputs": {"x": ["1", 0]}},
    }
    order = ai_local._workflow_node_order(wf)
    assert len(order) == 2  # 环保护：不重复归位、不死循环


# ---------------------------------------------------------------------------
# 2. 模板规范化：提取工作流作者配置的真实采样参数
# ---------------------------------------------------------------------------
def test_normalize_extracts_workflow_params():
    t = {"id": "tpl_distill", "name": "蒸馏", "workflow": _real_wf()}  # 顶层无 steps/cfg/尺寸
    norm = ai_local._normalize_t2i_template(t)
    # 蒸馏模型真实参数：不被前端通用默认值(20/7.0/1024x576)覆盖
    assert norm["steps"] == 8, norm
    assert norm["cfg"] == 1.0, norm
    assert norm["width"] == 854, norm
    assert norm["height"] == 480, norm
    assert norm["scheduler"] == "simple", norm
    assert norm["id"] == "tpl_distill"


# ---------------------------------------------------------------------------
# 3. template_id 解析
# ---------------------------------------------------------------------------
def test_resolve_by_template_id():
    tpl = {"id": "tpl_x", "name": "x", "workflow": _real_wf()}
    with mock.patch("routers._list_t2i_templates", return_value=[tpl]):
        out = routers._resolve_t2i_template_from_body({"template_id": "tpl_x"})
    assert out is not None
    assert out["id"] == "tpl_x"
    assert out["steps"] == 8  # 规范化后仍带工作流真实参数


def test_resolve_missing_id_returns_none():
    with mock.patch("routers._list_t2i_templates", return_value=[]):
        assert routers._resolve_t2i_template_from_body({"template_id": "nope"}) is None
        assert routers._resolve_t2i_template_from_body({"prompt": "x"}) is None


def test_resolve_inline_dict():
    out = routers._resolve_t2i_template_from_body(
        {"template": {"id": "inline", "name": "内联", "workflow": _real_wf()}})
    assert out is not None
    assert out["id"] == "inline"


# ---------------------------------------------------------------------------
# 4. 端点携带 template_id：params 落地 template 且采用模板缺省参数
# ---------------------------------------------------------------------------
def test_generate_endpoint_carries_template():
    tpl = {"id": "tpl_x", "name": "蒸馏", "workflow": _real_wf()}
    with mock.patch("routers._list_t2i_templates", return_value=[tpl]), \
         mock.patch("routers._stop_comfy_execution", return_value=None):
        r = client.post("/api/v1/t2i/generate",
                        json={"prompt": "一只在雨中的赛博朋克城市", "template_id": "tpl_x"})
        assert r.status_code == 200, r.text
        task_id = r.json()["data"]["task_id"]

    conn = db.get_conn()
    row = conn.execute(
        "SELECT params FROM image_tasks WHERE task_id=?", (task_id,)).fetchone()
    conn.close()
    assert row is not None
    params = json.loads(row["params"])
    assert params.get("template", {}).get("id") == "tpl_x", params  # 模板已落地
    # 前端未显式指定 steps/cfg/尺寸 → 采用模板缺省（蒸馏参数），而非通用默认
    assert params["steps"] == 8, params
    assert params["cfg"] == 1.0, params
    assert params["width"] == 854, params
    assert params["height"] == 480, params


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
