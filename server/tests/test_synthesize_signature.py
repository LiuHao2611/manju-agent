# -*- coding: utf-8 -*-
"""合成全集相关回归测试：
1. synthesize_project_video 必须接受 _emitter 参数（worker 会传入以驱动步骤进度），
   2026-08 因签名只有 (project_id, out_path, options) 而 worker 传 4 个参数导致
   「takes 2 to 3 positional arguments but 4 were given」。
2. 步骤进度用 step_by_name（条件性步骤安全 no-op），见 progress.ProgressEmitter。
"""
import inspect
import unittest

import ai_local


class TestSynthesizeSignature(unittest.TestCase):
    def test_synthesize_project_video_accepts_emitter(self):
        params = list(inspect.signature(ai_local.synthesize_project_video).parameters)
        self.assertIn("project_id", params)
        self.assertIn("out_path", params)
        self.assertIn("options", params)
        self.assertIn("_emitter", params)
        # 位置参数数量：project_id, out_path, options, _emitter = 4
        positional = [p for p in params
                      if inspect.signature(ai_local.synthesize_project_video)
                      .parameters[p].default is inspect.Parameter.empty
                      or p == "options" or p == "_emitter"]
        # 至少前两个是必须的（project_id, out_path）
        self.assertEqual(params[0], "project_id")
        self.assertEqual(params[1], "out_path")


if __name__ == "__main__":
    unittest.main()
