#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剧本扩写步骤级进度真实化 · 机器判定单测（设计文档 §4.2/§9 红线）。

背景（2026-08-19 用户反馈）：expand_story 曾把 step0/1/2 在 LLM 调用前瞬间连发
（前端看到 2/4 后卡住 2 分钟 = 假进度，违反 §4.2「progress 必须来自后端真实推进」
与 §9「禁止前端假进度动画」）。本次修复后必须机器判定：

  ① 步骤时序对应真实工作：LLM 被调用那一刻，emitter cursor 必须停在 step1
     （「生成设定总表」），step2（「生成分场描述」）必须在模型返回之后才出现；
  ② 每个步骤事件必须携带 model（§4.2 ③「当前调用模型名」数据源）；
  ③ 关键节点有日志（调用模型 / 模型返回 / 兜底告警），事件序 start→step0→step1→(log)→step2→step3→completed；
  ④ 兜底路径诚实打点：模型不可用时日志含「兜底」，meta.fallback 置位且任务仍正常收敛（不静默）。

验证方式：注入 fake publish_fn 收集 WS 事件（不依赖真实 WS/LLM，零外部服务）。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402
db.init_db()

import ai_local  # noqa: E402
from progress import ProgressEmitter  # noqa: E402

STORY = "周岩穿着洗得发白的蓝白校服，黑色短发，瘦高个子，站在教学楼走廊尽头。程晴披着及肩黑发，快步追上来。\n"


class _Collector(object):
    """fake publish_fn：收集 (channel, event, payload)。"""

    def __init__(self):
        self.events = []

    def __call__(self, channel, event, data):
        self.events.append({"channel": channel, "event": event, "data": data or {}})

    def steps(self):
        return [e for e in self.events if e["event"] == "step"]

    def logs(self):
        out = []
        for e in self.events:
            lg = e["data"].get("log")
            if lg:
                out.append(lg)  # step 事件也携带 log（进入该步的日志）
        return out


_LLM_JSON = (
    '{"setting": {"characters": [{"name": "周岩", "role": "主角", "desc": "高中生", '
    '"identity_card_draft": {"outfit": "蓝白校服", "hairstyle": "黑色短发", "body_type": "瘦高"}}], '
    '"scenes": [{"name": "教学楼走廊", "desc": "黄昏的走廊"}], "tone": "青春", "theme": "救赎", "conflict": "时间循环"}, '
    '"scenes": [{"title": "走廊告别", "summary": "周岩与程晴在走廊对话", "characters": ["周岩", "程晴"], '
    '"location": "教学楼走廊", "beat": "开场"}]}'
)


def _run_expand(model_config=None, llm_cursor_probe=None, ollama_ok=True, llm_raw=_LLM_JSON):
    """跑一次 expand_story，注入事件收集器 + 可选的 LLM 调用时序探针。"""
    col = _Collector()
    emitter = ProgressEmitter("expand-test", steps=["解析原文", "生成设定总表", "生成分场描述", "导演校验"],
                              model="probe", publish_fn=col, db_persist=False)

    def fake_ollama_available(model=None, **kw):
        return ollama_ok

    def fake_ollama_chat(prompt, **kw):
        if llm_cursor_probe is not None:
            llm_cursor_probe.append(emitter._cursor)  # 记录 LLM 被调用那一刻的步骤游标
        return llm_raw

    def fake_online_llm(prompt, cfg):
        # settings 默认走在线 doubao（_resolve 会把 local 覆盖为 online），必须一并 patch，
        # 否则会真实访问在线模型。
        if llm_cursor_probe is not None:
            llm_cursor_probe.append(emitter._cursor)
        return llm_raw, {"provider": "online", "model": cfg.get("model")}

    with mock.patch.object(ai_local, "ollama_available", fake_ollama_available), \
            mock.patch.object(ai_local, "ollama_chat", fake_ollama_chat), \
            mock.patch.object(ai_local, "_call_online_llm", fake_online_llm):
        result = ai_local.expand_story(STORY, model_config=model_config, emitter=emitter)
    return result, col, emitter


class ExpandProgressStepTest(unittest.TestCase):
    """①②③ 步骤时序 / model 透传 / 事件序与日志。"""

    def test_step2_emitted_only_after_llm_returns(self):
        """核心红线：LLM 调用时 cursor 必须是 1（设定总表），step2 必须在模型返回后才推。"""
        probe = []
        result, col, emitter = _run_expand(
            model_config={"provider": "local", "model": "fake-model-x"}, llm_cursor_probe=probe)
        self.assertEqual(probe, [1], "LLM 调用时步骤游标应为 1（生成设定总表），实际 %r" % probe)
        # step2 出现在 LLM 返回之后：事件序里 step(index=2) 必须存在（归一化阶段）
        step_idx = [s["data"]["step"] for s in col.steps()]
        self.assertEqual(step_idx, [0, 1, 2, 3], "步骤事件序应为 0→1→2→3，实际 %r" % step_idx)

    def test_step_events_carry_model_and_log(self):
        """§4.2 ③：每个步骤事件必须带 model；关键步日志非空。"""
        result, col, emitter = _run_expand(
            model_config={"provider": "local", "model": "fake-model-x"})
        steps = col.steps()
        self.assertTrue(steps, "必须有 step 事件")
        for s in steps:
            self.assertEqual(s["data"].get("model"), "fake-model-x",
                             "step 事件缺 model：%r" % s["data"])
        step1 = [s for s in steps if s["data"]["step"] == 1][0]
        self.assertIn("fake-model-x", step1["data"].get("log") or "", "step1 日志应含模型名")
        self.assertEqual(emitter.status, "done")
        self.assertIsNotNone(result["detailed_story"])

    def test_event_sequence_start_step_completed_with_logs(self):
        """事件序 start→step0→step1→(log)→step2→step3→completed；日志含调用与返回。"""
        result, col, emitter = _run_expand(
            model_config={"provider": "local", "model": "fake-model-x"})
        seq = [e["event"] for e in col.events]
        self.assertEqual(seq[0], "start")
        self.assertEqual(seq[-1], "completed")
        self.assertIn("step", seq)
        logs = " | ".join(col.logs())
        self.assertIn("调用模型", logs, "日志区应有「调用模型…」打点，实际：%s" % logs)
        self.assertIn("模型返回", logs, "日志区应有「模型返回」打点，实际：%s" % logs)
        # trace_id 贯穿（§4.2 ①）：所有事件同 trace_id
        tids = {e["data"].get("trace_id") for e in col.events}
        self.assertEqual(len(tids), 1, "事件 trace_id 必须唯一且贯穿：%r" % tids)


class ExpandFallbackHonestyTest(unittest.TestCase):
    """④ 模型不可用时：抛 ModelUnavailableError，任务诚实收敛为 failed（不再静默兜底）。"""

    def _run_unavailable(self, llm_raw="这不是 JSON"):
        col = _Collector()
        emitter = ProgressEmitter("expand-test",
                                  steps=["解析原文", "生成设定总表", "生成分场描述", "导演校验"],
                                  model="probe", publish_fn=col, db_persist=False)

        def fake_ollama_chat(prompt, **kw):
            if llm_raw is None:
                raise ai_local.ModelUnavailableError("模拟：模型不可用")
            return llm_raw

        def fake_online_llm(prompt, cfg):
            # settings 默认走在线 doubao，必须一并 patch 在线分支，否则真实访问在线模型。
            if llm_raw is None:
                return None, {"error": "模拟：模型不可用"}
            return llm_raw, {"provider": "online", "model": cfg.get("model")}

        with mock.patch.object(ai_local, "ollama_chat", fake_ollama_chat), \
                mock.patch.object(ai_local, "_call_online_llm", fake_online_llm):
            err = None
            try:
                ai_local.expand_story(STORY, model_config={"provider": "local", "model": "fake-model-x"},
                                      emitter=emitter)
            except ai_local.ModelUnavailableError as e:
                err = str(e)
        return err, col, emitter

    def test_model_unavailable_raises_and_fails(self):
        """模型不可用 → 抛 ModelUnavailableError，日志含「不可用」，任务收敛 failed。"""
        err, col, emitter = self._run_unavailable(llm_raw=None)
        self.assertIsNotNone(err, "模型不可用必须抛 ModelUnavailableError")
        self.assertEqual(emitter.status, "failed", "任务必须收敛为 failed（不再静默兜底）")
        logs = " | ".join(col.logs())
        self.assertIn("不可用", logs, "模型不可用必须打点，实际：%s" % logs)

    def test_json_parse_fail_raises_and_fails(self):
        """LLM 返回不可解析 → 解析失败路径也必须抛 ModelUnavailableError，任务收敛 failed。"""
        err, col, emitter = self._run_unavailable(llm_raw="这不是 JSON")
        self.assertIsNotNone(err, "解析失败应抛 ModelUnavailableError")
        self.assertEqual(emitter.status, "failed")
        self.assertIn("失败", " | ".join(col.logs()), "任务失败必须打点，实际：%s" % " | ".join(col.logs()))


if __name__ == "__main__":
    unittest.main()
