#!/usr/bin/env python3
"""ProgressEmitter 步骤进度 model 字段的覆盖行为 · 机器判定单测。

背景：前端分镜编排「调用模型: X」行来自 steps_json.model。
emitter 创建时传的 model（如 'seedance-2.0-pro' 抽象名）会被
step(index, name, model=...) 的 model 参数覆盖。
在线视频分支（online_video_gen）必须把别名映射后的真实 model 显式传进来，
否则用户看到的「调用模型」是抽象名，与「实际提交」不一致。
"""
import unittest

from progress import ProgressEmitter


class TestProgressEmitterModelOverride(unittest.TestCase):
    def test_default_model_kept_without_step_model(self):
        e = ProgressEmitter(task_id="t1", model="seedance-2.0-pro")
        e.step(1, "提交")
        self.assertEqual(e.model, "seedance-2.0-pro",
                         "step 没传 model 时应保持 emitter 初始值")

    def test_step_model_overrides_initial(self):
        """在线视频分支必须这样覆盖：把别名映射后的真实 model 传进 step。"""
        e = ProgressEmitter(task_id="t1", model="seedance-2.0-pro")
        e.step(1, "提交", model="doubao-seedance-1-0-pro-fast-251015")
        self.assertEqual(
            e.model, "doubao-seedance-1-0-pro-fast-251015",
            "step(model=...) 必须覆盖初始 model，UI 才能看到「实际提交的模型」",
        )


if __name__ == "__main__":
    unittest.main()
