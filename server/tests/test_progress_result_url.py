# -*- coding: utf-8 -*-
"""进度推送必须携带产物链接：done() 写入 self.result 后，completed 事件的 payload
必须包含 result/result_url，否则前端 onEvent('completed') 会因 data.result_url 为空
误判「产物缺失」→ 假失败（2026-08 真实复现：后端合成成功但前端报合成失败）。
"""
import unittest

import progress


def _make(sink):
    return progress.ProgressEmitter(
        task_id="t1", channel="task:t1", trace_id="trace_x",
        publish_fn=lambda ch, ev, p: sink.append((ev, p)))


class TestProgressResultUrl(unittest.TestCase):
    def test_completed_payload_carries_result_url(self):
        sent = []
        e = _make(sent)
        e.done(result="/file?name=synth_abc.mp4")
        completed = [p for (ev, p) in sent if ev == "completed"]
        self.assertTrue(completed, "应推送 completed 事件")
        payload = completed[-1]
        self.assertEqual(payload.get("result_url"), "/file?name=synth_abc.mp4")
        self.assertEqual(payload.get("result"), "/file?name=synth_abc.mp4")

    def test_failed_payload_has_no_result_url(self):
        sent = []
        e = _make(sent)
        e.fail("some reason")
        failed = [p for (ev, p) in sent if ev == "failed"]
        self.assertTrue(failed)
        # failed 时 result 应为 None（不影响前端 failed 分支）
        self.assertIsNone(failed[-1].get("result_url"))


if __name__ == "__main__":
    unittest.main()
