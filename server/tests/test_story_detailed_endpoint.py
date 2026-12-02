#!/usr/bin/env python3
"""P1 §4.3 story/detailed 端点测试（扩写产物读取，供前端右侧展示面板）。

覆盖（机器判定，非零退出码）：
  ① 项目不存在 → ApiError("PROJECT_NOT_FOUND")，前端得 4xx 而非静默空数据；
  ② 项目存在但无扩写产物 → has_detailed=False（前端据此隐藏面板，不报错）；
  ③ 有 detailed_story（合法 JSON 字符串）→ has_detailed=True + summary 数量正确；
  ④ detailed_story 是坏 JSON（历史脏数据）→ 优雅降级 has_detailed=False，不抛 500。

全部 mock get_conn / fetch_one，不触真实 DB。
"""
import asyncio
import json
import os
import sys
import unittest
from unittest import mock

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # server/
sys.path.insert(0, SERVER)

import routers  # noqa: E402


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if coro else None


class DetailedStoryEndpointTest(unittest.TestCase):
    def _call(self, row_value):
        fake_conn = mock.MagicMock()
        with mock.patch.object(routers, "get_conn", return_value=fake_conn), \
             mock.patch.object(routers, "fetch_one", return_value=row_value):
            return _run(routers.get_detailed_story("proj_x"))

    def test_project_not_found_raises(self):
        from routers import ApiError
        with self.assertRaises(ApiError) as ctx:
            self._call(None)
        # PROJECT_NOT_FOUND 映射到 40404（common.ERROR_CODES）；真实断言，不糊弄
        self.assertEqual(ctx.exception.http_status, 404)
        self.assertIn("项目不存在", ctx.exception.message)

    def test_no_detailed_story_returns_has_detailed_false(self):
        res = self._call({"detailed_story": None, "updated_at": 100})
        self.assertEqual(res["data"]["has_detailed"], False)
        self.assertIsNone(res["data"]["detailed_story"])

    def test_valid_detailed_story_returns_summary(self):
        ds = {
            "setting": {
                "characters": [{"name": "A"}, {"name": "B"}, {"name": "C"}],
                "scenes": [{"name": "S1"}, {"name": "S2"}],
                "tone": "克制", "theme": "放手", "conflict": "执念 vs 现实",
            },
            "scenes": [{"title": "场一"}, {"title": "场二"}, {"title": "场三"}, {"title": "场四"}, {"title": "场五"}],
        }
        res = self._call({"detailed_story": json.dumps(ds, ensure_ascii=False), "updated_at": 200})
        self.assertEqual(res["data"]["has_detailed"], True)
        s = res["data"]["summary"]
        self.assertEqual(s["characters_count"], 3)
        self.assertEqual(s["scenes_in_setting_count"], 2)
        self.assertEqual(s["scene_chapters_count"], 5)
        self.assertEqual(s["tone"], "克制")
        self.assertEqual(s["theme"], "放手")
        self.assertEqual(s["conflict"], "执念 vs 现实")
        self.assertEqual(res["data"]["detailed_story"]["scenes"][0]["title"], "场一")

    def test_corrupt_detailed_story_degrades_gracefully(self):
        # 历史脏数据（坏 JSON 字符串）→ has_detailed=False，不抛 500
        res = self._call({"detailed_story": "{not valid json", "updated_at": 300})
        self.assertEqual(res["data"]["has_detailed"], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
