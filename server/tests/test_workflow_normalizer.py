# -*- coding: utf-8 -*-
"""通用工作流兼容层 Layer0 Normalizer 机器判定测试（pytest + assert，非零退出）。

覆盖设计文档 §5 验收：
    1. 黄金对 round-trip：基础文生图-非api.json -> 归一化 -> 与 基础文生图unet.json 等价
    2. 幂等：API 格式输入 -> 原样不变
    3. 全目录不崩：23 个文件逐一归一化不抛异常，unmapped 有报告
    4. 零臆造：无 schema 节点不产生凭空字段名
    5. EmptyLatentImage 实测顺序 [height, width, batch_size]（修正设计文档 §2.2 笔误）
"""
import json
import os
import sys

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

from workflow_compat import (
    is_api_format,
    is_ui_format,
    normalize,
    normalize_with_report,
)


_EVIDENCE_BASE = r"D:\AI\json"


def _evidence_dir():
    if not os.path.isdir(_EVIDENCE_BASE):
        pytest.skip("证据基线目录 D:\\AI\\json 不存在")
    for name in os.listdir(_EVIDENCE_BASE):
        if name.startswith("\u5b97\u5e08"):  # "宗师"
            return os.path.join(_EVIDENCE_BASE, name)
    pytest.skip("证据基线子目录（宗师工作流们）不存在")


def _load(marker):
    d = _evidence_dir()
    for f in os.listdir(d):
        if f.endswith(".json") and marker in f:
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                return json.load(fh)
    pytest.skip(f"未找到含 {marker!r} 的证据文件")


def _links_of(ir):
    """提取所有 link 引用 (node_id, input_name) -> (from_node, from_slot)。"""
    links = {}
    for nid, node in ir.items():
        if not isinstance(node, dict):
            continue
        for name, val in node.get("inputs", {}).items():
            if (
                isinstance(val, list) and len(val) == 2
                and isinstance(val[0], str) and isinstance(val[1], int)
            ):
                links[(str(nid), name)] = (str(val[0]), val[1])
    return links


def _scalars_of(ir, skip=("text",)):
    """提取所有标量 input（非 link 引用），跳过 text（黄金对两文件提示词不同）。"""
    scalars = {}
    for nid, node in ir.items():
        if not isinstance(node, dict):
            continue
        for name, val in node.get("inputs", {}).items():
            if name in skip:
                continue
            if not (
                isinstance(val, list) and len(val) == 2 and isinstance(val[0], str)
            ):
                scalars[(str(nid), name)] = val
    return scalars


# ---------------------------------------------------------------------------
# 验收 1：黄金对 round-trip
# ---------------------------------------------------------------------------

def test_golden_pair_roundtrip():
    ui = _load("\u975eapi")      # 基础文生图-非api.json（"非api"）
    api = _load("unet")          # 基础文生图unet.json
    assert is_ui_format(ui), "黄金对 UI 侧应为 UI 格式"
    assert is_api_format(api), "黄金对 API 侧应为 API 格式"

    ir = normalize(ui)

    # 1) 节点数等价
    assert set(ir.keys()) == set(api.keys()), \
        f"节点集合不一致: 归一化={sorted(ir.keys())} 期望={sorted(api.keys())}"
    # 2) class_type 等价
    for nid in api:
        assert ir[nid]["class_type"] == api[nid]["class_type"], \
            f"节点 {nid} class_type 不一致: {ir[nid]['class_type']} != {api[nid]['class_type']}"
    # 3) link 拓扑等价
    assert _links_of(ir) == _links_of(api), "link 拓扑不一致"
    # 4) 标量值等价（除 text）
    assert _scalars_of(ir) == _scalars_of(api), "标量 input 不一致"


# ---------------------------------------------------------------------------
# 验收 2：幂等
# ---------------------------------------------------------------------------

def test_api_idempotent():
    api = _load("unet")
    ir = normalize(api)
    assert ir == api, "API 格式输入应原样返回（幂等）"


def test_api_format_returns_copy():
    api = _load("unet")
    ir = normalize(api)
    ir["1"] = {"class_type": "mutated"}
    assert "1" not in api, "normalize 不应污染输入（深拷贝）"


# ---------------------------------------------------------------------------
# 验收 3：全目录不崩
# ---------------------------------------------------------------------------

def test_all_files_no_crash():
    d = _evidence_dir()
    files = []
    for root, _dirs, fs in os.walk(d):
        for f in fs:
            if f.endswith(".json"):
                files.append(os.path.join(root, f))
    assert len(files) >= 23, f"证据基线应至少 23 个 json，实测 {len(files)}"

    for path in files:
        with open(path, encoding="utf-8") as fh:
            wf = json.load(fh)
        if is_ui_format(wf):
            ir, unmapped = normalize_with_report(wf)
            assert isinstance(ir, dict), f"{path} 归一化未产出 dict"
            assert isinstance(unmapped, list), f"{path} unmapped 报告缺失"
        else:
            ir = normalize(wf)
            assert isinstance(ir, dict), f"{path} 归一化未产出 dict"


# ---------------------------------------------------------------------------
# 验收 4：零臆造
# ---------------------------------------------------------------------------

def test_no_fabrication():
    fake = {
        "nodes": [
            {"id": 1, "type": "CompletelyUnknownNode", "widgets_values": [42, "hello"],
             "inputs": [{"name": "x", "link": 1}]},
            {"id": 2, "type": "PreviewImage", "inputs": [{"name": "images", "link": 2}],
             "widgets_values": []},
        ],
        "links": [
            [1, 2, 0, 1, 0, "IMAGE"],
            [2, 1, 0, 2, 0, "IMAGE"],
        ],
    }
    ir, unmapped = normalize_with_report(fake)
    assert unmapped == ["1"], "未知节点应进入 unmapped 报告"
    node1 = ir["1"]
    assert node1["class_type"] == "CompletelyUnknownNode"
    # 只有 link 转换的 x + 降级的 _widgets_values，无任何凭空字段名
    assert set(node1["inputs"].keys()) == {"x", "_widgets_values"}
    assert node1["inputs"]["x"] == ["2", 0]
    assert node1["inputs"]["_widgets_values"] == [42, "hello"]


def test_known_link_only_node_not_unmapped():
    fake = {
        "nodes": [
            {"id": 1, "type": "VAEDecode",
             "inputs": [{"name": "samples", "link": 1}, {"name": "vae", "link": 2}],
             "widgets_values": []},
        ],
        "links": [
            [1, 3, 0, 1, 0, "LATENT"],
            [2, 4, 0, 1, 1, "VAE"],
        ],
    }
    ir, unmapped = normalize_with_report(fake)
    assert unmapped == [], "已知纯 link 节点不应误报 unmapped"
    assert ir["1"]["inputs"] == {"samples": ["3", 0], "vae": ["4", 0]}


# ---------------------------------------------------------------------------
# EmptyLatentImage 实测顺序（修正设计文档 §2.2 笔误）
# ---------------------------------------------------------------------------

def test_empty_latent_widget_order():
    ui = {
        "nodes": [
            {"id": 1, "type": "EmptyLatentImage", "widgets_values": [720, 1280, 1],
             "inputs": []},
        ],
        "links": [],
    }
    ir = normalize(ui)
    assert ir["1"]["inputs"] == {"height": 720, "width": 1280, "batch_size": 1}
