#!/usr/bin/env python3
"""P1 参考图集 · 步骤级 ProgressEmitter 接线离线测试（不依赖 ComfyUI / InsightFace）。

覆盖（§4.2 步骤级真实进度，禁止假进度）：
  ① features.generate_standard_portrait 在 emitter 传入时推进「生成标准肖像」(step 0)；
  ② features.generate_reference_set 在 emitter 传入时推进「生成参考图集(4张)」(step 1)；
  ③ routers._process_ref_task 全程经真实 ProgressEmitter 推 WS：
       生成标准肖像 → 生成参考图集(4张) → 导演校验（完整性）→ completed(done)，
       三步顺序 + 终态 done 均由捕获的 WS 事件机器判定（非零退出码）；
  ④ 失败路径：参考图集生成抛错 → emitter.fail(str(e)) → 终态 failed + 失败原因不静默。

全部走注入 publish_fn / mock，不触碰真实 ComfyUI、DB、WS 通道。
"""
import os
import sys
import unittest
from unittest import mock

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # server/
sys.path.insert(0, SERVER)

import realtime                                      # noqa: E402
from progress import ProgressEmitter                 # noqa: E402
import features                                      # noqa: E402
import routers                                        # noqa: E402

EVENTS = []  # (channel, event, payload)


def _fake_publish(channel, event, payload):
    EVENTS.append((channel, event, payload))


def _step_names():
    return [p["step_name"] for (_, ev, p) in EVENTS if ev == "step"]


class RefSetEmitterTest(unittest.TestCase):
    def setUp(self):
        EVENTS.clear()
        # 捕获所有 WS 事件（ProgressEmitter 默认走 realtime.publish）
        self._pub = mock.patch.object(realtime, "publish", _fake_publish)
        self._pub.start()
        self.addCleanup(self._pub.stop)
        # 屏蔽真实悬浮球推送（_process_ref_task 内 from realtime import ...）
        self._n = mock.patch.object(realtime, "publish_director_notice", lambda *a, **k: None)
        self._r = mock.patch.object(realtime, "publish_director_review", lambda *a, **k: None)
        self._n.start(); self._r.start()
        self.addCleanup(self._n.stop); self.addCleanup(self._r.stop)

    # ---- ① / ② 功能层 emitter 钩子 ----
    # 注：_generate_one 现返回 4/5 元组 (ref_id, url, has_vector, render_plan[, prompt])，
    # mock 必须带 render_plan 位（工作流可自定义改造后的新形状）。
    def test_generate_standard_portrait_emits_step0(self):
        em = ProgressEmitter("t-sp", steps=["生成标准肖像"], model="ComfyUI", publish_fn=lambda *a: None)
        with mock.patch.object(features.reference_set, "_generate_one",
                               return_value=("rid", "url", True, {"template_name": "t"})), \
             mock.patch.object(features.reference_set, "get_style_anchor_for_asset",
                               return_value=None):
            features.generate_standard_portrait("asset_x", emitter=em)
        self.assertEqual(em.steps[em._cursor], "生成标准肖像")
        self.assertEqual(em._cursor, 0)

    def test_generate_reference_set_emits_step1(self):
        # 与真实 _process_ref_task 步骤形状一致（3 步，参考图集为索引 1）
        em = ProgressEmitter("t-rs", steps=["生成标准肖像", "生成参考图集(4张)"],
                             model="ComfyUI", publish_fn=lambda *a: None)
        with mock.patch.object(features.reference_set, "_generate_one",
                               return_value=("rid", "url", True, {"template_name": "t"})), \
             mock.patch.object(features.reference_set, "get_style_anchor_for_asset",
                               return_value=None):
            features.generate_reference_set("asset_x", emitter=em)
        self.assertEqual(em._cursor, 1)
        self.assertEqual(em.steps[em._cursor], "生成参考图集(4张)")

    def test_emitter_none_is_noop(self):
        # 不传 emitter 时不应抛错（向后兼容）
        with mock.patch.object(features.reference_set, "_generate_one",
                               return_value=("rid", "url", True, {"template_name": "t"})), \
             mock.patch.object(features.reference_set, "get_style_anchor_for_asset",
                               return_value=None):
            out = features.generate_reference_set("asset_x")
        self.assertIn("items", out)

    # ---- ③ 队列消费者端到端（2026-09-18 适配链式实现：mock generate_reference_chain）----
    def test_process_ref_task_emits_chain_steps_then_done(self):
        fake_conn = mock.MagicMock()

        def _fake_fetch(conn, sql, params=()):
            if "asset_ref_tasks" in sql:
                return {"engine": "online", "img_cfg": None}
            if "FROM assets" in sql and "name" in sql:
                return {"name": "测试角色"}
            if "FROM projects" in sql:
                return {}
            if "SELECT type FROM assets" in sql:
                return {"type": "role"}
            return {}

        def _fake_chain(asset_id, emitter=None, engine=None, img_cfg=None):
            if emitter:
                emitter.step(0, "生成基础设定图", model="在线模型")
                emitter.step(1, "生成定妆照", model="在线模型")
            return {"asset_id": asset_id,
                    "items": [{"ref_kind": "standard_portrait", "image_url": "http://x/p.png"}],
                    "failed": [], "plans": [{"template_name": "t", "engine": engine}]}

        with mock.patch.object(features, "generate_reference_chain", side_effect=_fake_chain), \
             mock.patch.object(features, "get_identity_card",
                               return_value={"outfit": "藏青中山装", "hairstyle": "背头",
                                             "body_type": "高瘦"}), \
             mock.patch.object(features, "build_overview_image", return_value="http://x/ov.png"), \
             mock.patch.object(routers, "_director_review_asset",
                               return_value={"passed": True, "summary": "一致性通过"}), \
             mock.patch.object(routers, "get_conn", return_value=fake_conn), \
             mock.patch.object(routers, "fetch_one", side_effect=_fake_fetch), \
             mock.patch("llm_logs.start_llm_log", return_value="ref-log-t"), \
             mock.patch("llm_logs.update_llm_log"), \
             mock.patch("llm_logs.log_event"), \
             mock.patch("llm_logs.mark_retry"):
            routers._process_ref_task("task_001", "asset_001", "proj_001")

        names = _step_names()
        self.assertEqual(names, ["生成基础设定图", "生成定妆照", "导演校验（完整性）", "拼接设定总览图"])
        completed = [p for (_, ev, p) in EVENTS if ev == "completed"]
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["status"], "done")

    # ---- ④ 失败路径诚实上浮 ----
    def test_process_ref_task_fails_honestly_on_generate_error(self):
        def _fake_fetch(conn, sql, params=()):
            if "asset_ref_tasks" in sql:
                return {"engine": "online", "img_cfg": None}
            if "FROM assets" in sql and "name" in sql:
                return {"name": "测试角色"}
            if "FROM projects" in sql:
                return {}
            if "SELECT type FROM assets" in sql:
                return {"type": "role"}
            return {}

        with mock.patch.object(features, "generate_reference_chain",
                               side_effect=RuntimeError("在线模型 404：模型未开通")), \
             mock.patch.object(features, "get_identity_card",
                               return_value={"outfit": "x", "hairstyle": "y", "body_type": "z"}), \
             mock.patch.object(routers, "get_conn", return_value=mock.MagicMock()), \
             mock.patch.object(routers, "fetch_one", side_effect=_fake_fetch), \
             mock.patch("llm_logs.start_llm_log", return_value="ref-log-f"), \
             mock.patch("llm_logs.update_llm_log"), \
             mock.patch("llm_logs.log_event"), \
             mock.patch("llm_logs.mark_retry"):
            routers._process_ref_task("task_err", "asset_err", "proj_err")

        failed = [p for (_, ev, p) in EVENTS if ev == "failed"]
        self.assertEqual(len(failed), 1)
        # 失败原因进入 log 字段（ProgressEmitter.fail 写入 final_reason + log）
        self.assertIn("在线模型 404", failed[0]["log"])
        self.assertEqual(failed[0]["status"], "failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
