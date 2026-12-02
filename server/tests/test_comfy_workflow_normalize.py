# -*- coding: utf-8 -*-
"""通用兼容层 _normalize_comfy_workflow 单元测试。

覆盖三类高频 ComfyUI 导出问题 + 幂等性 + 「只补缺不改写」边界：
  1) VAEDecode 缺 samples → 自动接采样器 LATENT 输出；
  2) 仅 PreviewImage 无 SaveImage → 转 SaveImage；
  3) 尊重用户调试好的参数：硬编码提示词/采样参数原样保留，不被改成 {{...}} 占位符（界面参数不覆盖）。
"""
import os
import sys
import unittest

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

from ai_local import _normalize_comfy_workflow


class TestNormalizeComfyWorkflow(unittest.TestCase):

    def _lumina2_broken_workflow(self):
        """模拟「文生图加放大(api)」模板的原始坏状态（Lumina2 风格，cfg=1 零化 negative）。"""
        return {
            "7": {"class_type": "VAEDecode", "inputs": {"vae": ["15", 0]}},  # 缺 samples
            "10": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["18", 0]}},
            "11": {"class_type": "KSampler", "inputs": {
                "seed": 1, "steps": 8, "cfg": 1, "sampler_name": "euler", "scheduler": "simple",
                "denoise": 1, "model": ["16", 0], "positive": ["18", 0],
                "negative": ["10", 0], "latent_image": ["17", 0]}},
            "12": {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]}},
            "15": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
            "16": {"class_type": "ModelSamplingAuraFlow", "inputs": {"shift": 3, "model": ["13", 0]}},
            "17": {"class_type": "EmptyLatentImage", "inputs": {"width": 1280, "height": 720, "batch_size": 1}},
            "18": {"class_type": "CLIPTextEncode", "inputs": {
                "text": "迪丽热巴 颁奖晚会 硬编码提示词", "clip": ["14", 0]}},
        }

    def test_vaedecode_missing_samples_is_filled(self):
        wf = self._lumina2_broken_workflow()
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["7"]["inputs"].get("samples"), ["11", 0])

    def test_preview_image_becomes_save_image(self):
        wf = self._lumina2_broken_workflow()
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["12"]["class_type"], "SaveImage")
        self.assertEqual(out["12"]["inputs"]["images"], ["7", 0])
        self.assertTrue(out["12"]["inputs"].get("filename_prefix"))

    def test_hardcoded_positive_prompt_preserved(self):
        # 用户调试好的硬编码提示词原样保留，不被界面 prompt 覆盖（不改成 {{prompt}}）
        wf = self._lumina2_broken_workflow()
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["18"]["inputs"]["text"], "迪丽热巴 颁奖晚会 硬编码提示词")

    def test_negative_via_conditioning_zero_out_untouched(self):
        # negative 经 ConditioningZeroOut（零化 positive = 无负提示词），节点本身不被改写
        wf = self._lumina2_broken_workflow()
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["10"]["class_type"], "ConditioningZeroOut")
        self.assertEqual(out["10"]["inputs"]["conditioning"], ["18", 0])

    def test_direct_hardcoded_prompt_preserved(self):
        # SD1.5 风格：positive/negative 各一个独立 CLIPTextEncode，硬编码提示词保留
        wf = {
            "3": {"class_type": "KSampler", "inputs": {
                "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "正提示词硬编码"}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "负提示词硬编码"}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}},
        }
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["6"]["inputs"]["text"], "正提示词硬编码")
        self.assertEqual(out["7"]["inputs"]["text"], "负提示词硬编码")

    def test_idempotent(self):
        wf = self._lumina2_broken_workflow()
        once = _normalize_comfy_workflow(wf)
        twice = _normalize_comfy_workflow(once)
        self.assertEqual(once, twice)

    def test_does_not_mutate_input(self):
        wf = self._lumina2_broken_workflow()
        _normalize_comfy_workflow(wf)
        self.assertNotIn("samples", wf["7"]["inputs"])
        self.assertEqual(wf["12"]["class_type"], "PreviewImage")
        self.assertIn("硬编码提示词", wf["18"]["inputs"]["text"])

    def test_existing_save_image_not_rewritten(self):
        # 已有 SaveImage 时，PreviewImage 保持原样（只补缺不改写）
        wf = {
            "3": {"class_type": "KSampler", "inputs": {
                "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}"}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}"}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "mine"}},
            "10": {"class_type": "PreviewImage", "inputs": {"images": ["8", 0]}},
        }
        out = _normalize_comfy_workflow(wf)
        self.assertEqual(out["10"]["class_type"], "PreviewImage")
        self.assertEqual(out["9"]["inputs"]["filename_prefix"], "mine")

    def test_non_dict_passthrough(self):
        self.assertIsNone(_normalize_comfy_workflow(None))
        self.assertEqual(_normalize_comfy_workflow([]), [])


if __name__ == "__main__":
    unittest.main()
