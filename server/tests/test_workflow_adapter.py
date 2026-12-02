"""workflow_adapter 机器判定测试（pytest + assert，非零退出）。

覆盖：识别(checkpoint/unet/LoRA/I2I) + 意图注入 + 自动兜底底模 + I2I 缺图诚实报错 + 渲染计划结构。
"""
import os
import sys
import types

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, _SERVER)

from features import workflow_adapter as wf


# 避免导入真实 ai_local（重依赖），注入假底模取值
_FAKE_CKPT = "v1-5-pruned-emaonly.safetensors"
_FAKE_UNET = "some_unet.safetensors"


@pytest.fixture(autouse=True)
def _fake_ai_local(monkeypatch):
    fake = types.ModuleType("ai_local")
    fake._get_comfy_checkpoint = lambda: _FAKE_CKPT
    sys.modules["ai_local"] = fake
    monkeypatch.setattr(wf, "_default_unet_name", lambda: _FAKE_UNET)
    yield
    sys.modules.pop("ai_local", None)


def _default_wf():
    return {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 0, "steps": 28, "cfg": 8.5, "sampler_name": "euler",
            "scheduler": "normal", "denoise": 1.0,
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
            "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "<AUTO>"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 1024, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}},
    }


def _unet_wf():
    return {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": "<AUTO>", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": "clip.safetensors", "type": "stable_diffusion"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": "vae.safetensors"}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 1, "steps": 20, "cfg": 7.0,
            "model": ["10", 0], "positive": ["6", 0], "negative": ["7", 0],
            "latent_image": ["5", 0]}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 768, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["11", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["11", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["12", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}},
    }


def _lora_wf():
    w = _default_wf()
    w["4b"] = {"class_type": "LoraLoader", "inputs": {
        "model": ["4", 0], "clip": ["4", 1],
        "lora_name": "orig.safetensors", "strength_model": 0.8, "strength_clip": 0.8}}
    w["3"]["inputs"]["model"] = ["4b", 0]
    w["6"]["inputs"]["clip"] = ["4b", 1]
    w["7"]["inputs"]["clip"] = ["4b", 1]
    return w


def _i2i_wf():
    w = _default_wf()
    w["1"] = {"class_type": "LoadImage", "inputs": {"image": "init.png"}}
    w["2"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["1", 0], "vae": ["4", 2]}}
    w["3"]["inputs"]["latent_image"] = ["2", 0]
    return w


def test_analyze_default_checkpoint_t2i():
    a = wf.analyze_workflow(_default_wf())
    assert a["model_loader"]["type"] == "checkpoint"
    assert a["model_loader"]["name_key"] == "ckpt_name"
    assert a["latent"]["mode"] == "t2i"
    assert a["positive"]["node"] == "6"
    assert a["negative"]["node"] == "7"
    assert a["sampler"] == "3"
    assert a["output_node"] == "9"
    assert a["params"]["sampler"]["steps"] == 28
    assert a["params"]["size"] == {"width": 768, "height": 1024}


def test_apply_intent_injects_and_autofills_checkpoint():
    a = wf.analyze_workflow(_default_wf())
    intent = {"prompt": "P", "negative": "N", "seed": 123, "steps": 30,
              "cfg": 9.0, "width": 768, "height": 1024}
    adapted, plan = wf.apply_intent(_default_wf(), intent, a, template_name="T")
    assert adapted["4"]["inputs"]["ckpt_name"] == _FAKE_CKPT
    assert adapted["6"]["inputs"]["text"] == "P"
    assert adapted["7"]["inputs"]["text"] == "N"
    assert adapted["3"]["inputs"]["seed"] == 123
    assert adapted["3"]["inputs"]["cfg"] == 9.0
    assert adapted["5"]["inputs"]["width"] == 768
    assert plan["model"]["name"] == _FAKE_CKPT
    assert plan["template_name"] == "T"
    assert plan["mode"] == "t2i"


def test_analyze_and_apply_unet_workflow():
    a = wf.analyze_workflow(_unet_wf())
    assert a["model_loader"]["type"] == "unet"
    assert a["model_loader"]["name_key"] == "unet_name"
    adapted, plan = wf.apply_intent(_unet_wf(), {"prompt": "x"}, a)
    assert adapted["10"]["inputs"]["unet_name"] == _FAKE_UNET
    assert plan["model"]["type"] == "unet"
    # 自带 clip/vae 不被覆盖
    assert adapted["11"]["inputs"]["clip_name"] == "clip.safetensors"
    assert adapted["12"]["inputs"]["vae_name"] == "vae.safetensors"


def test_lora_nodes_recognized_and_injected():
    a = wf.analyze_workflow(_lora_wf())
    assert len(a["loras"]) == 1
    assert a["loras"][0]["class_type"] == "LoraLoader"
    adapted, plan = wf.apply_intent(_lora_wf(), {"prompt": "y", "loras": [
        {"name": "my.safetensors", "strength_model": 1.0, "strength_clip": 0.5}]}, a)
    lnode = adapted[a["loras"][0]["node"]]["inputs"]
    assert lnode["lora_name"] == "my.safetensors"
    assert lnode["strength_model"] == 1.0
    assert lnode["strength_clip"] == 0.5
    assert plan["loras"][0]["name"] == "my.safetensors"


def test_i2i_requires_init_image_honest_error():
    a = wf.analyze_workflow(_i2i_wf())
    assert a["latent"]["mode"] == "i2i"
    with pytest.raises(RuntimeError):
        wf.apply_intent(_i2i_wf(), {"prompt": "z"}, a)


class _DummyConn:
    def close(self):
        pass


def test_get_reference_workflow_default_when_no_setting(monkeypatch):
    monkeypatch.setattr(wf, "get_conn", lambda: _DummyConn())
    monkeypatch.setattr(wf, "fetch_one", lambda conn, sql, params=(): None)
    wf_ = wf.get_reference_workflow()
    assert isinstance(wf_, dict)
    assert wf_.get("4", {}).get("class_type") == "CheckpointLoaderSimple"


def test_get_reference_workflow_custom_raw(monkeypatch):
    raw = _unet_wf()
    fake_row = {"value": '{"source":"custom","raw":%s}' % __import__("json").dumps(raw)}

    def _fake_fetch(conn, sql, params=()):
        if params and params[0] == "reference.workflow":
            return fake_row
        return None

    monkeypatch.setattr(wf, "get_conn", lambda: _DummyConn())
    monkeypatch.setattr(wf, "fetch_one", _fake_fetch)
    assert wf.get_reference_workflow()["10"]["class_type"] == "UNETLoader"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
