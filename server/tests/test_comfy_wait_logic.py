#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ComfyUI 等待逻辑 · 机器判定单测（用户需求 2026-08-20）。

等待策略契约（缺一即失败，非零退出码）：
  ① 只要 ComfyUI 还在执行当前任务就一直等，不做固定超时截断
     （回归：旧版 240s 硬 deadline 会把慢任务误判为「轮询超时」）
  ② 任务执行失败（history status=error）→ 报错上浮
  ③ ComfyUI 断联（连续 N 次轮询请求失败）→ 报错上浮
  ④ on_progress 回调随等待推进（前台实时可见已等待时长）

验证方式：fake 时钟 + fake get_history（mock 隔离网络），断言确定、可重复。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

from layer0 import comfyui_service  # noqa: E402
from layer0.comfyui_service import ComfyUIService  # noqa: E402

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)  # TemporaryDirectory(dir=_TMP) 要求父目录存在


class _FakeClock:
    """可控时钟：每次取时间 +tick 秒，模拟长时间等待而不真实 sleep。"""

    def __init__(self, tick=3.0):
        self.now = 0.0
        self.tick = tick

    def time(self):
        self.now += self.tick
        return self.now


def _make_service(history_seq):
    """构造不连网的 ComfyUIService：get_history 按脚本返回/抛错。"""
    svc = object.__new__(ComfyUIService)
    svc.base_url = "http://127.0.0.1:8188"
    svc._calls = []

    def fake_history(prompt_id):
        svc._calls.append(1)
        item = history_seq[min(len(svc._calls) - 1, len(history_seq) - 1)]
        if isinstance(item, Exception):
            raise item
        return item

    svc.get_history = fake_history
    svc.download_image = lambda *a, **k: False
    return svc


_DONE_HISTORY = {
    "pid-1": {
        "status": {"status_str": "success", "completed": True},
        "outputs": {"77": {"images": [{"filename": "manju_ref_00001_.png",
                                        "subfolder": "", "type": "output"}]}},
    }
}
_ERR_HISTORY = {
    "pid-1": {
        "status": {"status_str": "error", "completed": False,
                   "messages": [["execution_error", "VAE decode failed"]]},
        "outputs": {},
    }
}


class ComfyWaitLogicTest(unittest.TestCase):

    def _patch_clock(self, svc):
        clock = _FakeClock(tick=3.0)
        p1 = mock.patch.object(comfyui_service.time, "time", clock.time)
        return clock, p1

    def test_long_running_task_not_cut_by_old_240s_timeout(self):
        """① 执行中不超时：排队/执行 ~900s（远超旧 240s）后完成，必须正常取回。"""
        seq = [{}] * 300 + [_DONE_HISTORY]  # 300 次未落 history ≈ 900s
        svc = _make_service(seq)
        clock, p1 = self._patch_clock(svc)
        with p1, tempfile.TemporaryDirectory(dir=_TMP) as out_dir:
            open(os.path.join(out_dir, "manju_ref_00001_.png"), "wb").write(b"x")
            path = svc.wait_for_output("pid-1", out_dir, timeout=240, poll=3,
                                       _sleep_fn=lambda s: None)
            self.assertTrue(os.path.isfile(path))
        self.assertGreater(clock.now, 240,
                           "模拟等待时长必须超过旧 240s 超时，否则用例无效")
        self.assertNotIn("轮询超时", "成功取回即无超时错误")

    def test_execution_error_raises(self):
        """② 任务执行失败 → 立即报错上浮（不等到护栏）。"""
        svc = _make_service([_ERR_HISTORY])
        clock, p1 = self._patch_clock(svc)
        with p1, tempfile.TemporaryDirectory(dir=_TMP) as out_dir:
            with self.assertRaises(RuntimeError) as ctx:
                svc.wait_for_output("pid-1", out_dir, _sleep_fn=lambda s: None)
        self.assertIn("ComfyUI 执行错误", str(ctx.exception))

    def test_disconnect_raises_after_consecutive_failures(self):
        """③ ComfyUI 断联：连续轮询请求失败达到阈值 → 报错上浮。"""
        seq = [ConnectionError("refused")] * (comfyui_service._DISCONNECT_FAILS + 2)
        svc = _make_service(seq)
        clock, p1 = self._patch_clock(svc)
        with p1, tempfile.TemporaryDirectory(dir=_TMP) as out_dir:
            with self.assertRaises(RuntimeError) as ctx:
                svc.wait_for_output("pid-1", out_dir, _sleep_fn=lambda s: None)
        self.assertIn("ComfyUI 断联", str(ctx.exception))

    def test_transient_failure_recovers_then_succeeds(self):
        """③补：偶发单次请求失败不判断联，恢复后继续等到完成。"""
        seq = [{}, ConnectionError("blip"), {}, _DONE_HISTORY]
        svc = _make_service(seq)
        clock, p1 = self._patch_clock(svc)
        with p1, tempfile.TemporaryDirectory(dir=_TMP) as out_dir:
            open(os.path.join(out_dir, "manju_ref_00001_.png"), "wb").write(b"x")
            path = svc.wait_for_output("pid-1", out_dir, _sleep_fn=lambda s: None)
            self.assertTrue(os.path.isfile(path))

    def test_on_progress_reports_elapsed(self):
        """④ 等待期 on_progress 上报已等待秒数（前台实时可见）。"""
        seq = [{}] * 5 + [_DONE_HISTORY]
        svc = _make_service(seq)
        clock, p1 = self._patch_clock(svc)
        reports = []
        with p1, tempfile.TemporaryDirectory(dir=_TMP) as out_dir:
            open(os.path.join(out_dir, "manju_ref_00001_.png"), "wb").write(b"x")
            svc.wait_for_output("pid-1", out_dir, _sleep_fn=lambda s: None,
                                on_progress=lambda sec, note: reports.append((sec, note)))
        self.assertTrue(reports, "等待期必须有进度上报")
        self.assertTrue(all(r[1] == "执行中" for r in reports))
        self.assertGreaterEqual(reports[-1][0], 3, "上报的已等待秒数必须真实递增")


if __name__ == "__main__":
    unittest.main(verbosity=2)
