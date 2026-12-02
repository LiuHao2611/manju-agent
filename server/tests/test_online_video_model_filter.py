#!/usr/bin/env python3
"""在线视频模型识别 + 列表过滤 · 机器判定单测。

修复后下拉框应能：①把 wan2-* 识别为在线视频模型；②过滤掉 Shutdown 的。
"""
import os
import sys
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SERVER)

import online_video_gen as ovg  # noqa: E402


class TestIsOnlineModel(unittest.TestCase):
    def test_wan2_is_recognized(self):
        """wan2-1-14b-i2v-250225 等 wan2 系列必须判为在线（之前 wan2 漏判）。"""
        self.assertTrue(ovg.is_online_model("wan2-1-14b-i2v-250225"))
        self.assertTrue(ovg.is_online_model("wan2-1-14b-t2v-250225"))
        self.assertTrue(ovg.is_online_model("doubao-seedance-1-0-pro-fast-251015"))
        self.assertTrue(ovg.is_online_model("kling-v1-5"))
        self.assertTrue(ovg.is_online_model("vidu-q3"))

    def test_unrelated_models_not_recognized(self):
        """文本/图生图模型不应判为视频。"""
        self.assertFalse(ovg.is_online_model("deepseek-v4-pro-260425"))
        self.assertFalse(ovg.is_online_model("doubao-seedream-5-0-pro-260628"))


class TestGetOnlineVideoModelsFilters(unittest.TestCase):
    """get_online_video_models 过滤 Shutdown + 优选视频家族。"""

    def _patch_models(self, ids_with_status):
        def fake_json(method, url, payload=None, timeout=20, headers=None):
            return {"data": [{"id": i, "status": s} for i, s in ids_with_status]}
        return mock.patch("online_video_gen._http_json", side_effect=fake_json)

    def test_shutdown_models_filtered_out(self):
        with self._patch_models([
            ("doubao-seedance-1-0-pro-fast-251015", ""),          # 视频家族 → 保留
            ("wan2-1-14b-i2v-250225", "Shutdown"),                 # Shutdown → 过滤
            ("doubao-seedance-1-0-lite-i2v-250428", "Retiring"),   # 视频家族（Retiring 仍可调用）→ 保留
        ]):
            r = ovg.get_online_video_models("volcano", "https://x", "k")
        ids = r["models"]
        self.assertIn("doubao-seedance-1-0-pro-fast-251015", ids)
        self.assertIn("doubao-seedance-1-0-lite-i2v-250428", ids,
                      "Retiring 的视频模型仍可调，必须出现在下拉框")
        self.assertNotIn("wan2-1-14b-i2v-250225", ids,
                         "Shutdown 模型不应出现，会误导用户选择已下架的")

    def test_non_video_families_excluded(self):
        """文本/图生图等不应混进下拉框。"""
        with self._patch_models([
            ("doubao-seedance-1-0-pro-fast-251015", ""),
            ("deepseek-v4-pro-260425", ""),
            ("doubao-seedream-5-0-260128", ""),
            ("qwen3-32b-20250429", ""),
        ]):
            r = ovg.get_online_video_models("volcano", "https://x", "k")
        self.assertIn("doubao-seedance-1-0-pro-fast-251015", r["models"])
        for not_video in ("deepseek-v4-pro-260425", "doubao-seedream-5-0-260128", "qwen3-32b-20250429"):
            self.assertNotIn(not_video, r["models"])

    def test_source_is_remote(self):
        with self._patch_models([("doubao-seedance-1-0-pro-fast-251015", "")]):
            r = ovg.get_online_video_models("volcano", "https://x", "k")
        self.assertEqual(r["source"], "remote")


class TestVolcanoApiFailureFallback(unittest.TestCase):
    """方舟 API 拉取失败时（_http_json 抛异常）→ 兜底返回通用推荐列表。"""

    def test_fallback_on_api_failure(self):
        with mock.patch("online_video_gen._http_json",
                        side_effect=Exception("connection refused")):
            r = ovg.get_online_video_models("volcano", "https://x", "k")
        self.assertEqual(r["source"], "fallback")
        self.assertTrue(len(r["models"]) > 0, "API 失败时必须仍有兜底推荐列表")

    def test_non_volcano_provider_unaffected(self):
        """openai 之类的 provider 不走火山分支（无法验证开通状态）。"""
        with mock.patch("online_video_gen._http_json",
                        return_value={"data": [{"id": "any-model-x"}]}):
            r = ovg.get_online_video_models("openai", "https://x", "k")
        self.assertEqual(r["source"], "fallback")


if __name__ == "__main__":
    unittest.main()
