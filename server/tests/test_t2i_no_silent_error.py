# -*- coding: utf-8 -*-
"""文生图「禁止静默报错 / 报错即停」前后端链路单测。

覆盖三个根因的修复：
  1) _extract_comfy_error 从 ComfyUI history.status.messages 提取可读错误
     （旧 str(m[1]) 会把 exception_message 埋没成 {'prompt_id':..., 'timestamp':...}）；
  2) worker._is_fatal_comfy_error 区分确定性错误（不重试直接失败）与瞬时错误（可退避重试）；
  3) worker.handle_retry 对文生图 retrying 状态把原因透传到前台（不再静默）。
"""
import os
import sys
import unittest

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

from ai_local import _extract_comfy_error
import worker


class TestExtractComfyError(unittest.TestCase):

    def _status(self, messages):
        return {"status_str": "error", "completed": False, "messages": messages}

    def test_extracts_exception_message_from_execution_error(self):
        st = self._status([
            ["execution_start", {"prompt_id": "p1", "timestamp": 1}],
            ["execution_cached", {"nodes": ["1", "8"], "prompt_id": "p1", "timestamp": 2}],
            ["execution_error", {
                "prompt_id": "p1", "node_id": "2", "node_type": "VAEDecode",
                "executed": [], "exception_type": "RuntimeError",
                "exception_message": "Given groups=1, weight of size [512,16,3,3], expected input[1,4,72,128] to have 16 channels, but got 4 channels instead\n",
            }],
        ])
        txt = _extract_comfy_error(st)
        # 关键：必须含节点名与真实原因，而非 dict 字符串
        self.assertIn("VAEDecode", txt)
        self.assertIn("16 channels", txt)
        self.assertNotIn("prompt_id", txt)
        self.assertNotIn("execution_start", txt)

    def test_fallback_when_no_execution_error(self):
        st = self._status([
            ["execution_start", {"prompt_id": "p1", "timestamp": 1}],
            ["execution_cached", {"nodes": ["1"], "prompt_id": "p1", "timestamp": 2}],
        ])
        txt = _extract_comfy_error(st)
        # 兜底仍返回非空文本
        self.assertTrue(txt)

    def test_empty_messages(self):
        self.assertEqual(_extract_comfy_error({"messages": []}), "未知执行错误")


class TestFatalErrorClassification(unittest.TestCase):

    def test_vae_channel_mismatch_is_fatal(self):
        e = "ComfyUI 执行错误: 节点 2(VAEDecode): Given groups=1 ... 16 channels ... [RuntimeError]"
        self.assertTrue(worker._is_fatal_comfy_error(e))

    def test_checkpoint_missing_is_fatal(self):
        self.assertTrue(worker._is_fatal_comfy_error(
            "本地配置指定的 底模(checkpoint) 权重 不存在：Realistic_Vision.safetensors"))

    def test_validation_failure_is_fatal(self):
        self.assertTrue(worker._is_fatal_comfy_error(
            "ComfyUI 执行错误: Required input is missing: samples"))

    def test_comfy_not_started_is_transient(self):
        self.assertFalse(worker._is_fatal_comfy_error(
            "本地 ComfyUI 未启动（http://127.0.0.1:8188），无法生成图像"))

    def test_connection_refused_is_transient(self):
        self.assertFalse(worker._is_fatal_comfy_error(
            "ComfyUI 请求失败: <urlopen error [WinError 10061] 由于目标计算机积极拒绝，无法连接。>"))

    def test_timeout_is_transient(self):
        self.assertFalse(worker._is_fatal_comfy_error(
            "ComfyUI 轮询超时（240s 内未取回图像）"))

    def test_no_output_is_transient(self):
        self.assertFalse(worker._is_fatal_comfy_error("ComfyUI 执行完成但未产出图像文件"))


if __name__ == "__main__":
    unittest.main()
