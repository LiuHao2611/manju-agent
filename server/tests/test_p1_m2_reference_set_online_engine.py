#!/usr/bin/env python3
"""P1 M2 · 参考图集生成引擎切换（本地 ComfyUI / 在线模型）单元测试。

覆盖：
  ① _generate_one(engine="online") 正确路由到 _generate_one_online（不触碰本地 ComfyUI 分支）；
  ② _generate_one_online 的 render_plan 诚实标记 engine=online + provider/model 透传；
  ③ 在线图向量提取失败时 has_vector=False（诚实标记，绝不落库假向量）；
  ④ 向量提取成功时 has_vector=True 且 face_vector 非 None。

全部 mock 外部依赖（online_img_gen / insightface / 下载 / 落盘 / 落库），
不触碰真实 ComfyUI、不落真实文件、不污染全局 MANJU_DB_PATH。
"""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

import features  # reference_set 模块（features 包入口）

# fake online_img_gen 模块（避免真实模块 import 副作用：requests/网络等）
_FAKE_ONLINE = types.ModuleType("online_img_gen")


class ReferenceSetOnlineEngineTest(unittest.TestCase):
    def test_engine_online_routes_to_online_generator(self):
        """engine='online' 必须路由到 _generate_one_online，且透传 asset_id/ref_kind/img_cfg。"""
        fake_return = ("rid-1", "/file?name=ref-x.png", False, {"engine": "online"})
        with mock.patch.object(
            features.reference_set, "_generate_one_online", return_value=fake_return
        ) as m:
            out = features.reference_set._generate_one(
                "asset_a", "front", engine="online",
                img_cfg={"provider": "openai", "model": "gpt-image-1"})

        m.assert_called_once()
        args, kwargs = m.call_args
        self.assertEqual(args[0], "asset_a", "asset_id 必须透传")
        self.assertEqual(args[1], "front", "ref_kind 必须透传")
        self.assertEqual(kwargs["img_cfg"], {"provider": "openai", "model": "gpt-image-1"},
                         "img_cfg 必须透传")
        self.assertEqual(out, fake_return)

    def test_online_plan_marks_engine_and_honest_vector(self):
        """向量提取失败 → has_vector=False（诚实），render_plan engine=online + provider/model 透传。"""
        fake_online = types.ModuleType("online_img_gen")
        fake_online.online_generate_image = mock.Mock(
            return_value=({"images": [{"url": "http://x/img.png"}]}, None))
        fake_online.get_img_online_config = mock.Mock(
            return_value={"provider": "siliconflow", "apiBase": "", "apiKey": "", "model": ""})

        tmp_img = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp")
        os.makedirs(tmp_img, exist_ok=True)
        tmp_img = os.path.join(tmp_img, "fake_online_src.png")
        with open(tmp_img, "wb") as f:
            f.write(b"IMG")

        conn_mock = mock.MagicMock()
        store_mock = mock.MagicMock(return_value="rid-1")
        with mock.patch.dict(sys.modules, {"online_img_gen": fake_online}), \
             mock.patch.object(features.reference_set, "get_conn", return_value=conn_mock), \
             mock.patch.object(features.reference_set, "get_style_anchor_for_asset", return_value={}), \
             mock.patch.object(features.reference_set, "_build_prompt", return_value="test prompt"), \
             mock.patch.object(features.reference_set, "_download_online_image", return_value=tmp_img), \
             mock.patch.object(features.reference_set, "_persist_reference_image",
                               return_value="/file?name=ref-x-front.png"), \
             mock.patch.object(features.reference_set, "_store_reference", store_mock), \
             mock.patch.object(features, "extract_face_vector",
                               side_effect=RuntimeError("no detectable face")):
            ref_id, url, has_vector, plan = features.reference_set._generate_one_online(
                "asset_a", "front", img_cfg={"provider": "openai", "model": "gpt-image-1"})

        self.assertEqual(ref_id, "rid-1")
        self.assertEqual(url, "/file?name=ref-x-front.png")
        self.assertFalse(has_vector, "向量提取失败必须诚实 has_vector=False（绝不谎报 512 维）")
        self.assertEqual(plan["engine"], "online", "render_plan 必须标记 engine=online")
        self.assertEqual(plan["provider"], "openai", "provider 必须透传")
        self.assertEqual(plan["model"], "gpt-image-1", "model 必须透传")
        self.assertEqual(plan["nodes"], ["online_image_gen"])

        # 落库调用：向量失败时 face_vector 必须为 None（不落假向量）
        store_mock.assert_called_once()
        args, _ = store_mock.call_args
        self.assertEqual(args[1], "asset_a")
        self.assertEqual(args[2], "front")
        self.assertEqual(args[3], "/file?name=ref-x-front.png")
        self.assertIsNone(args[4], "向量失败时 face_vector 必须为 None")

    def test_online_vector_success_marks_has_vector(self):
        """向量提取成功 → has_vector=True 且 face_vector 非 None。"""
        fake_online = types.ModuleType("online_img_gen")
        fake_online.online_generate_image = mock.Mock(
            return_value=({"images": [{"url": "http://x/img.png"}]}, None))
        fake_online.get_img_online_config = mock.Mock(
            return_value={"provider": "siliconflow", "apiBase": "", "apiKey": "", "model": ""})

        tmp_img = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp")
        os.makedirs(tmp_img, exist_ok=True)
        tmp_img = os.path.join(tmp_img, "fake_online_src2.png")
        with open(tmp_img, "wb") as f:
            f.write(b"IMG")

        import numpy as np
        vec = np.zeros(512, dtype="float32")

        conn_mock = mock.MagicMock()
        store_mock = mock.MagicMock(return_value="rid-2")
        with mock.patch.dict(sys.modules, {"online_img_gen": fake_online}), \
             mock.patch.object(features.reference_set, "get_conn", return_value=conn_mock), \
             mock.patch.object(features.reference_set, "get_style_anchor_for_asset", return_value={}), \
             mock.patch.object(features.reference_set, "_build_prompt", return_value="test prompt"), \
             mock.patch.object(features.reference_set, "_download_online_image", return_value=tmp_img), \
             mock.patch.object(features.reference_set, "_persist_reference_image",
                               return_value="/file?name=ref-x-front.png"), \
             mock.patch.object(features.reference_set, "_store_reference", store_mock), \
             mock.patch.object(features, "extract_face_vector", return_value=vec):
            ref_id, url, has_vector, plan = features.reference_set._generate_one_online(
                "asset_a", "front")

        self.assertEqual(ref_id, "rid-2")
        self.assertTrue(has_vector, "向量提取成功必须 has_vector=True")
        args, _ = store_mock.call_args
        self.assertIsNotNone(args[4], "向量成功时 face_vector 必须非 None")


if __name__ == "__main__":
    unittest.main()
