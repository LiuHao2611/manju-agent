"""回归测试：在线视频首帧资产注入的「开镜头主体感知」逻辑。

根因（2026-09-14 用户反馈「视频开头男主嘴巴挂个闹钟」）：
在线视频引擎此前只要片段绑定了角色，就把角色肖像无脑注入为【开镜头】首帧，
而开镜头文本实为「白瓷闹钟 close_up」（道具特写）。模型把人脸与道具特写文本融合，
把闹钟渲染到男主嘴上。本测试覆盖修复后的判定：

  A. 道具特写开镜头（文本含物体、未提及角色名）→ 不注入角色首帧（纯文本），杜绝物体上脸
  B. 正常角色特写（文本提及角色名）→ 注入角色肖像（保持人物一致，行为不变）
  C. 绑定道具的开镜头 → 注入道具参考图（修复此前 prop 类型被忽略的 bug）
  D. characterless 镜头类型（insert/空镜）→ 跳过角色首帧
  E. 显式 first_frame 参数优先级最高
"""
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

import online_video_gen as ovg  # noqa: E402


class TestFirstFrameSubjectAware(unittest.TestCase):
    ROLE = "/tmp/__ff_role.png"
    SCENE = "/tmp/__ff_scene.png"
    PROP = "/tmp/__ff_prop.png"

    def setUp(self):
        # 用真实临时文件让首帧路径可被 isfile 校验（显式首帧分支需要）
        self._files = []
        for p in (self.ROLE, self.SCENE, self.PROP):
            fd, path = tempfile.mkstemp(suffix=".png", dir=os.path.join(_SERVER_ROOT, ".tmp"))
            os.close(fd)
            with open(path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            self._files.append(path)
        # 用常量覆盖模块内路径（仅用于非显式首帧分支断言）
        self._old_role, self._old_scene, self._old_prop = self.ROLE, self.SCENE, self.PROP

    def tearDown(self):
        for p in self._files:
            try:
                os.remove(p)
            except OSError:
                pass

    def _fake_collect(self, refs):
        role = scene = prop = None
        for a in (refs or []):
            t = a.get("asset_type") or a.get("type")
            if t == "role":
                role = self.ROLE
            elif t == "scene":
                scene = self.SCENE
            elif t == "prop":
                prop = self.PROP
        return role, scene, prop

    @contextmanager
    def _patch(self):
        m1 = mock.patch.object(ovg, "_collect_asset_images", side_effect=self._fake_collect)
        m2 = mock.patch.object(ovg, "_asset_names", return_value=["周岩"])
        m1.start()
        m2.start()
        try:
            yield (m1, m2)
        finally:
            m1.stop()
            m2.stop()

    # A. 道具特写开镜头：文本含「闹钟」、未提及角色名 → 不注入角色首帧
    def test_object_closeup_skips_role_first_frame(self):
        shots = [{
            "index": 1, "shot_type": "close_up",
            "description": "白瓷闹钟 秒针急急转动，铃声刺耳；清晨冷灰蓝光洒在钟面上。",
            "asset_refs": '[{"asset_id": "r1", "asset_type": "role"}]',
        }]
        with self._patch() as (m1, m2):
            path, src, note = ovg._resolve_first_frame(
                [{"asset_id": "r1", "asset_type": "role"}], {}, shots=shots)
        self.assertIsNone(path, "物体特写开镜头不应注入角色肖像首帧（否则物体渲染到人脸）")
        self.assertEqual(src, None)
        self.assertIn("角色", note)

    # B. 正常角色特写：文本提及角色名 → 注入角色肖像（行为不变）
    def test_character_closeup_injects_role(self):
        shots = [{
            "index": 1, "shot_type": "close_up",
            "description": "周岩 睁开眼，眼神疲惫而执着，半身正面肖像。",
            "asset_refs": '[{"asset_id": "r1", "asset_type": "role"}]',
        }]
        with self._patch() as (m1, m2):
            path, src, note = ovg._resolve_first_frame(
                [{"asset_id": "r1", "asset_type": "role"}], {}, shots=shots)
        self.assertEqual(path, self.ROLE)
        self.assertEqual(src, "role")

    # C. 绑定道具的开镜头 → 注入道具参考图（修复 prop 被忽略）
    def test_prop_bound_injects_prop_image(self):
        shots = [{
            "index": 1, "shot_type": "close_up",
            "description": "白瓷闹钟 特写",
            "asset_refs": '[{"asset_id": "p1", "asset_type": "prop"}]',
        }]
        with self._patch() as (m1, m2):
            path, src, note = ovg._resolve_first_frame(
                [{"asset_id": "p1", "asset_type": "prop"}], {}, shots=shots)
        self.assertEqual(path, self.PROP, "道具特写应注入道具参考图而非被忽略")
        self.assertEqual(src, "prop")

    # D. characterless 镜头类型：insert / 空镜 → 跳过角色首帧
    def test_insert_shot_skips_role(self):
        shots = [{
            "index": 1, "shot_type": "insert",
            "description": "",
            "asset_refs": '[{"asset_id": "r1", "asset_type": "role"}]',
        }]
        with self._patch() as (m1, m2):
            path, src, note = ovg._resolve_first_frame(
                [{"asset_id": "r1", "asset_type": "role"}], {}, shots=shots)
        self.assertIsNone(path)
        self.assertEqual(src, None)

    # E. 显式 first_frame 参数优先级最高
    def test_explicit_first_frame_priority(self):
        ext = tempfile.mkstemp(suffix=".png", dir=os.path.join(_SERVER_ROOT, ".tmp"))[1]
        with open(ext, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        try:
            with self._patch() as (m1, m2):
                path, src, note = ovg._resolve_first_frame(
                    [{"asset_id": "r1", "asset_type": "role"}],
                    {"first_frame": ext},
                    shots=[{"index": 1, "shot_type": "close_up",
                            "description": "白瓷闹钟", "asset_refs": '[]'}])
            self.assertEqual(path, ext)
            self.assertEqual(src, "first_frame")
        finally:
            try:
                os.remove(ext)
            except OSError:
                pass

    # F. 退化：无 shots 时保持原优先级（角色 > 道具 > 场景）
    def test_no_shots_keeps_legacy_priority(self):
        with self._patch() as (m1, m2):
            path, src, note = ovg._resolve_first_frame(
                [{"asset_id": "r1", "asset_type": "role"},
                 {"asset_id": "s1", "asset_type": "scene"}], {})
        self.assertEqual(path, self.ROLE)
        self.assertEqual(src, "role")


if __name__ == "__main__":
    unittest.main(verbosity=2)
