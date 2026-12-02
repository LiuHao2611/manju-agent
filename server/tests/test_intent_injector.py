# -*- coding: utf-8 -*-
"""通用工作流兼容层 Layer3 IntentInjector 机器判定测试（pytest + assert）。

覆盖设计文档 §5.3 验收：
    对 文生图加放大(api).json 注入 prompt/seed/steps/cfg 后，断言 KSampler 各字段
    为注入值、ConditioningZeroOut 未被改写负向；并覆盖深拷贝、别名、负向非零化、
    flux2 分写等分支。
"""
import json
import os
import sys

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

from workflow_compat import inject, probe


_EVIDENCE_BASE = r"D:\AI\json"


def _load_api_upscale():
    if not os.path.isdir(_EVIDENCE_BASE):
        pytest.skip("证据基线目录 D:\\AI\\json 不存在")
    for name in os.listdir(_EVIDENCE_BASE):
        if name.startswith("\u5b97\u5e08"):  # "宗师"
            d = os.path.join(_EVIDENCE_BASE, name)
            for f in os.listdir(d):
                if f.endswith(".json") and "(api)" in f:
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        return json.load(fh)
    pytest.skip("未找到 文生图加放大(api).json")


# ---------------------------------------------------------------------------
# 验收 3：注入正确性（lumina2_t2i）
# ---------------------------------------------------------------------------

def test_inject_lumina2_sampler_fields():
    wf = _load_api_upscale()
    intent = {"prompt": "一个测试提示词", "seed": 42, "steps": 20, "cfg": 7.5}
    ir = inject(wf, intent)

    analysis = probe(ir)
    assert analysis["arch"] == "lumina2_t2i", f"架构应为 lumina2_t2i，实际 {analysis['arch']}"
    sampler = analysis["roles"]["sampler"]

    assert ir[sampler]["inputs"]["seed"] == 42
    assert ir[sampler]["inputs"]["steps"] == 20
    assert ir[sampler]["inputs"]["cfg"] == 7.5


def test_inject_lumina2_positive_text():
    wf = _load_api_upscale()
    intent = {"prompt": "正向提示词注入"}
    ir = inject(wf, intent)

    analysis = probe(ir)
    positive = analysis["roles"]["positive"]
    assert positive is not None
    assert ir[positive]["class_type"] == "CLIPTextEncode"
    assert ir[positive]["inputs"]["text"] == "正向提示词注入"


def test_inject_lumina2_negative_zero_out_skipped():
    wf = _load_api_upscale()
    intent = {"negative": "不应写入的负向"}
    ir = inject(wf, intent)

    analysis = probe(ir)
    negative = analysis["roles"]["negative"]
    assert negative is not None
    assert ir[negative]["class_type"] == "ConditioningZeroOut"
    # 零化节点不被改写负向：无 text 字段，conditioning 引用保持不变
    assert "text" not in ir[negative]["inputs"]
    # 原始负向引用（文生图加放大 api 里 negative -> [10,0]，指向零化节点自身 input 为 [18,0]）
    assert ir[negative]["inputs"]["conditioning"] == ["18", 0]


def test_inject_does_not_mutate_input():
    wf = _load_api_upscale()
    snapshot = json.dumps(wf, ensure_ascii=False, sort_keys=True)
    inject(wf, {"prompt": "x", "seed": 1, "steps": 2, "cfg": 3.0, "negative": "y"})
    assert json.dumps(wf, ensure_ascii=False, sort_keys=True) == snapshot, \
        "inject 不得修改原输入"


def test_inject_alias_keys():
    wf = _load_api_upscale()
    # 用别名 prompt / negative_prompt，验证规整逻辑
    ir = inject(wf, {"prompt": "别名正向", "negative_prompt": "别名负向"})
    analysis = probe(ir)
    assert ir[analysis["roles"]["positive"]]["inputs"]["text"] == "别名正向"
    # 负向仍为零化跳过
    assert "text" not in ir[analysis["roles"]["negative"]]["inputs"]


def test_inject_empty_intent_returns_copy():
    wf = _load_api_upscale()
    ir = inject(wf, {})
    assert ir == wf
    ir["mutated"] = {"class_type": "X"}
    assert "mutated" not in wf


# ---------------------------------------------------------------------------
# 负向非零化（sd15 风格）：negative 正常注入
# ---------------------------------------------------------------------------

def _sd15_wf():
    return {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 0, "steps": 28, "cfg": 8.5, "sampler_name": "euler",
            "scheduler": "normal", "denoise": 1.0,
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
            "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "v1-5.safetensors"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 1024, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}},
    }


def test_inject_sd15_negative_non_zero():
    wf = _sd15_wf()
    ir = inject(wf, {"negative": "低质量，模糊", "seed": 99, "steps": 30, "cfg": 7.0})
    analysis = probe(ir)
    assert analysis["arch"] == "sd15_t2i"
    assert ir[analysis["roles"]["negative"]]["inputs"]["text"] == "低质量，模糊"
    assert ir[analysis["roles"]["sampler"]]["inputs"]["seed"] == 99


def test_inject_sd15_size():
    wf = _sd15_wf()
    ir = inject(wf, {"width": 640, "height": 512})
    latent = probe(ir)["roles"]["latent"]
    assert ir[latent]["inputs"]["width"] == 640
    assert ir[latent]["inputs"]["height"] == 512


# ---------------------------------------------------------------------------
# flux2 分写：seed -> RandomNoise，steps -> Flux2Scheduler，cfg -> CFGGuider
# ---------------------------------------------------------------------------

def _flux2_wf():
    return {
        "1": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["5", 0], "guider": ["4", 0], "sampler": ["6", 0],
            "sigmas": ["7", 0], "latent": ["8", 0]}},
        "2": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux2.safetensors", "weight_dtype": "fp8"}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "clip.safetensors", "type": "flux2", "device": "default"}},
        "4": {"class_type": "CFGGuider", "inputs": {"model": ["2", 0], "conditioning": ["9", 0], "cfg": 1.0}},
        "5": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
        "6": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "7": {"class_type": "Flux2Scheduler", "inputs": {"steps": 20, "denoise": 1.0}},
        "8": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1280, "height": 720, "batch_size": 1}},
        "9": {"class_type": "CLIPTextEncode", "inputs": {"text": "x", "clip": ["3", 0]}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["1", 0], "vae": ["11", 0]}},
        "11": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["10", 0]}},
    }


def test_inject_flux2_split_fields():
    wf = _flux2_wf()
    ir = inject(wf, {"seed": 7, "steps": 30, "cfg": 3.5})
    analysis = probe(ir)
    assert analysis["arch"] == "flux2_t2i", f"架构应为 flux2_t2i，实际 {analysis['arch']}"
    roles = analysis["roles"]
    assert ir[roles["noise"]]["inputs"]["noise_seed"] == 7
    assert ir[roles["scheduler"]]["inputs"]["steps"] == 30
    assert ir[roles["guider"]]["inputs"]["cfg"] == 3.5
