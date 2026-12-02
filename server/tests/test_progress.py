# -*- coding: utf-8 -*-
"""ProgressEmitter 单元测试（设计文档 §4.2 步骤级进度统一规范）。

机器判定：全部断言 + 非零退出码。覆盖：
- 事件格式完全符合 §4.2：{trace_id, task_id, step, step_name, progress, model, log, status}
- 步骤推进（step）+ 进度自动计算（0-1，真实来自后端）
- done/fail 终态 + 失败原因（不静默）
- trace_id 用 uuid4（禁 hash/随机）
- snapshot 结构
"""
import re
import uuid
import pytest
from progress import ProgressEmitter


class _Collector:
    """收集 publish 事件的 fake（替代 realtime.publish），用于机器判定。"""
    def __init__(self):
        self.events = []

    def __call__(self, channel, event, data):
        self.events.append({"channel": channel, "event": event, "data": data})

    def by_event(self, event):
        return [e for e in self.events if e["event"] == event]

    def assert_format(self, ev):
        d = ev["data"]
        for k in ("trace_id", "task_id", "step", "step_name", "progress", "model", "log", "status"):
            assert k in d, "事件缺字段 %s: %s" % (k, d)
        assert 0.0 <= d["progress"] <= 1.0, "progress 越界: %s" % d["progress"]
        assert re.fullmatch(r"[0-9a-f]{32}", d["trace_id"]), "trace_id 非 uuid4: %s" % d["trace_id"]


def test_start_emits_start_event_with_full_format():
    c = _Collector()
    em = ProgressEmitter("t1", trace_id="a" * 32, steps=["a", "b", "c"], publish_fn=c)
    em.start()
    starts = c.by_event("start")
    assert len(starts) == 1
    c.assert_format(starts[0])
    assert starts[0]["data"]["status"] == "running"
    assert starts[0]["data"]["progress"] == pytest.approx(0.0)


def test_step_advances_and_emits_step_event():
    c = _Collector()
    em = ProgressEmitter("t2", trace_id="b" * 32, steps=["组装", "提交", "生成中", "品控"], publish_fn=c)
    em.start()
    em.step(0, "组装", model="ComfyUI")
    em.step(1, "提交", model="ComfyUI")
    steps = c.by_event("step")
    assert len(steps) == 2
    for s in steps:
        c.assert_format(s)
    # cursor=1, 共4步 → progress = (1+1)/4 = 0.5
    assert steps[-1]["data"]["step"] == 1
    assert steps[-1]["data"]["step_name"] == "提交"
    assert steps[-1]["data"]["progress"] == pytest.approx(0.5)
    assert steps[-1]["data"]["model"] == "ComfyUI"


def test_progress_auto_calculated_three_steps():
    c = _Collector()
    em = ProgressEmitter("t3", trace_id="c" * 32, steps=["x", "y", "z"], publish_fn=c)
    # progress 取 4 位精度（round(…,4)），用 rel=1e-2 容差判定
    em.step(0)
    assert em.progress == pytest.approx(1 / 3, rel=1e-2)
    em.step(1)
    assert em.progress == pytest.approx(2 / 3, rel=1e-2)
    em.step(2)
    assert em.progress == pytest.approx(1.0)


def test_explicit_progress_override():
    c = _Collector()
    em = ProgressEmitter("t4", trace_id="d" * 32, steps=["x", "y"], publish_fn=c)
    em.step(0, progress=0.3)
    assert em.progress == pytest.approx(0.3)
    em.step(1, progress=0.9)
    assert em.progress == pytest.approx(0.9)


def test_done_sets_completed_and_progress_one():
    c = _Collector()
    em = ProgressEmitter("t5", trace_id="e" * 32, steps=["x", "y"], publish_fn=c)
    em.step(0)
    em.done(result="/file/x.mp4")
    dones = c.by_event("completed")
    assert len(dones) == 1
    c.assert_format(dones[0])
    assert dones[0]["data"]["status"] == "done"
    assert dones[0]["data"]["progress"] == pytest.approx(1.0)
    assert em.snapshot()["status"] == "done"
    assert em.snapshot()["reason"] is None


def test_fail_emits_failed_with_reason_and_not_silent():
    c = _Collector()
    em = ProgressEmitter("t6", trace_id="f" * 32, steps=["x", "y"], publish_fn=c)
    em.step(0)
    em.fail("运动检测未通过（静态画面）")
    fails = c.by_event("failed")
    assert len(fails) == 1
    c.assert_format(fails[0])
    assert fails[0]["data"]["status"] == "failed"
    assert "运动检测未通过" in fails[0]["data"]["log"]
    assert em.snapshot()["status"] == "failed"
    assert em.snapshot()["reason"] == "运动检测未通过（静态画面）"


def test_trace_id_auto_generated_as_uuid4():
    em = ProgressEmitter("t7", steps=["x"], publish_fn=lambda *a, **k: None)
    # uuid4().hex → 32 位十六进制
    assert re.fullmatch(r"[0-9a-f]{32}", em.trace_id)
    # 非 hash()/random 生成：两次不同
    em2 = ProgressEmitter("t8", steps=["x"], publish_fn=lambda *a, **k: None)
    assert em.trace_id != em2.trace_id


def test_log_appends_and_emits_log_event():
    c = _Collector()
    em = ProgressEmitter("t9", trace_id="9" * 32, steps=["x"], publish_fn=c)
    em.log("生成镜头 1/3")
    em.log("生成镜头 2/3")
    logs = c.by_event("log")
    assert len(logs) == 2
    assert em.snapshot()["log"] == ["生成镜头 1/3", "生成镜头 2/3"]


def test_db_persist_false_does_not_require_db():
    # 无 DB 环境也能正常推进（OPS：持久化失败静默，不阻断主流程）
    c = _Collector()
    em = ProgressEmitter("t10", trace_id="0" * 32, steps=["x", "y"], db_persist=False, publish_fn=c)
    em.step(0).step(1).done()
    assert em.snapshot()["status"] == "done"
    assert len(c.by_event("step")) == 2
