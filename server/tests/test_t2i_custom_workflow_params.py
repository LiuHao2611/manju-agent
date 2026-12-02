# -*- coding: utf-8 -*-
"""自定义 ComfyUI 工作流「参数不覆盖 + 占位符 opt-in 可调」单元测试。

覆盖（对应需求：导入的模板参数都是调试好的，不能被界面参数冲掉）：
1. _normalize_comfy_workflow 尊重用户调试好的参数：
   - 工作流硬编码的 KSampler/EmptyLatentImage 参数（steps/cfg/sampler/denoise/width/height
     等）原样保留，不被改成 {{...}} 占位符，也不被界面参数覆盖；
   - 工作流硬编码的提示词原样保留，不被界面 prompt 覆盖。
2. 占位符 opt-in 仍可用：仅当工作流本身已显式使用 {{...}} 占位符时，
   _comfy_text2img_custom 才用界面参数填充（类型保持）。
3. 幂等：normalize 不改写，重复调用结果一致。
"""
import os
import sys
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

import ai_local
from ai_local import _normalize_comfy_workflow


def _hardcoded_wf():
    """模拟用户从 ComfyUI 导出的 API 工作流（含调试好的硬编码尺寸/采样参数）。"""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "v1-5.safetensors"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 4}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 123, "steps": 8, "cfg": 1, "sampler_name": "euler", "scheduler": "normal",
            "denoise": 1.0, "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
            "latent_image": ["5", 0]}},
        # 提示词硬编码（用户调试好的固定描述）→ 应原样保留，不被界面 prompt 覆盖
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "my tuned positive prompt", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "my tuned negative prompt", "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "t2i"}},
    }


def _placeholder_wf():
    """工作流显式用占位符声明可调参数（opt-in）。"""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{checkpoint}}"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": "{{width}}", "height": "{{height}}", "batch_size": "{{batch_size}}"}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": "{{seed}}", "steps": "{{steps}}", "cfg": "{{cfg}}",
            "sampler_name": "{{sampler}}", "scheduler": "{{scheduler}}", "denoise": "{{denoise}}",
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}", "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "t2i"}},
    }


class TestHardcodedParamsNotOverridden(unittest.TestCase):
    """用户调试好的硬编码参数必须原样保留（不被界面参数覆盖）。"""

    def test_ksampler_hardcoded_preserved(self):
        out = _normalize_comfy_workflow(_hardcoded_wf())
        self.assertEqual(out["3"]["inputs"]["seed"], 123)
        self.assertEqual(out["3"]["inputs"]["steps"], 8)
        self.assertEqual(out["3"]["inputs"]["cfg"], 1)
        self.assertEqual(out["3"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(out["3"]["inputs"]["scheduler"], "normal")
        self.assertEqual(out["3"]["inputs"]["denoise"], 1.0)

    def test_emptylatentimage_hardcoded_preserved(self):
        out = _normalize_comfy_workflow(_hardcoded_wf())
        self.assertEqual(out["5"]["inputs"]["width"], 512)
        self.assertEqual(out["5"]["inputs"]["height"], 512)
        self.assertEqual(out["5"]["inputs"]["batch_size"], 4)

    def test_prompt_hardcoded_preserved(self):
        out = _normalize_comfy_workflow(_hardcoded_wf())
        self.assertEqual(out["6"]["inputs"]["text"], "my tuned positive prompt")
        self.assertEqual(out["7"]["inputs"]["text"], "my tuned negative prompt")

    def test_no_residual_placeholders_after_normalize(self):
        import json
        out = _normalize_comfy_workflow(_hardcoded_wf())
        self.assertNotIn("{{", json.dumps(out, ensure_ascii=False))


class TestPlaceholderOptInStillWorks(unittest.TestCase):
    """显式占位符的工作流仍可被界面参数填充（opt-in 可调）。"""

    def test_ksampler_advanced_placeholder(self):
        out = _normalize_comfy_workflow(_placeholder_wf())
        self.assertEqual(out["3"]["inputs"]["steps"], "{{steps}}")
        self.assertEqual(out["3"]["inputs"]["seed"], "{{seed}}")

    def test_idempotent_on_editable_params(self):
        once = _normalize_comfy_workflow(_placeholder_wf())
        twice = _normalize_comfy_workflow(once)
        self.assertEqual(once, twice)


class TestCustomWorkflowTypedFill(unittest.TestCase):
    """_comfy_text2img_custom 用类型保持方式填充占位符，数值必须为真实数字。"""

    def _run(self, wf):
        captured = {}
        with mock.patch.object(ai_local, "comfy_available", return_value=True), \
             mock.patch.object(ai_local, "_comfy_run",
                               side_effect=lambda filled, timeout, on_tick=None:
                               captured.setdefault("wf", filled) or "/fake/out.png"):
            ai_local._comfy_text2img_custom(
                wf, "a cat", negative="blurry", seed=42, width=1024, height=576,
                steps=28, cfg=7.5, sampler="dpmpp_2m", scheduler="karras",
                denoise=0.8, checkpoint="v1-5.safetensors")
        return captured["wf"]

    def test_hardcoded_not_overridden_by_ui(self):
        filled = self._run(_hardcoded_wf())
        # 硬编码参数保持用户调试好的值，界面 steps/cfg/sampler 不覆盖
        self.assertEqual(filled["3"]["inputs"]["steps"], 8)
        self.assertIsInstance(filled["3"]["inputs"]["steps"], int)
        self.assertEqual(filled["3"]["inputs"]["cfg"], 1)
        self.assertEqual(filled["3"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(filled["5"]["inputs"]["width"], 512)
        self.assertEqual(filled["6"]["inputs"]["text"], "my tuned positive prompt")
        self.assertEqual(filled["7"]["inputs"]["text"], "my tuned negative prompt")

    def test_placeholder_filled_and_typed(self):
        filled = self._run(_placeholder_wf())
        # EmptyLatentImage 尺寸/批量：真实 int
        self.assertEqual(filled["5"]["inputs"]["width"], 1024)
        self.assertIsInstance(filled["5"]["inputs"]["width"], int)
        self.assertEqual(filled["5"]["inputs"]["height"], 576)
        self.assertEqual(filled["5"]["inputs"]["batch_size"], 1)
        # KSampler 采样参数：真实数字
        self.assertEqual(filled["3"]["inputs"]["seed"], 42)
        self.assertIsInstance(filled["3"]["inputs"]["seed"], int)
        self.assertEqual(filled["3"]["inputs"]["steps"], 28)
        self.assertIsInstance(filled["3"]["inputs"]["steps"], int)
        self.assertEqual(filled["3"]["inputs"]["cfg"], 7.5)
        self.assertIsInstance(filled["3"]["inputs"]["cfg"], float)
        self.assertEqual(filled["3"]["inputs"]["denoise"], 0.8)
        self.assertIsInstance(filled["3"]["inputs"]["denoise"], float)
        # 字符串占位符保持字符串
        self.assertEqual(filled["3"]["inputs"]["sampler_name"], "dpmpp_2m")
        self.assertEqual(filled["3"]["inputs"]["scheduler"], "karras")
        self.assertEqual(filled["6"]["inputs"]["text"], "a cat")
        self.assertEqual(filled["7"]["inputs"]["text"], "blurry")

    def test_no_residual_placeholders(self):
        filled = self._run(_placeholder_wf())
        import json
        raw = json.dumps(filled, ensure_ascii=False)
        self.assertNotIn("{{", raw)


if __name__ == "__main__":
    unittest.main()
