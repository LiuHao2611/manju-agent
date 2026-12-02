#!/usr/bin/env python3
"""P1 参考图生成引擎降级链（REDUN-01）离线单元测试（不依赖 ComfyUI / 在线 Key）。

覆盖：
  ① _resolve_ref_engines：local/online 单引擎原样返回；auto 按 ComfyUI 可用性决定
     本地优先 / 在线优先的顺序。
  ② _is_comfy_unavailable_error：仅「ComfyUI 连接/服务/超时」类错误可降级；
     insightface 缺失 / 身份卡不完整 / 提示词为空等业务错误不降级（诚实上报）。
  ③ _process_ref_task 集成降级：auto 下本地失败→整套切在线重跑并成功；
     双引擎均失败给出汇总错误；业务错误不降级（直接失败，不静默切在线）。

全部走自建临时 sqlite（D 盘 .tmp），不污染全局 MANJU_DB_PATH。
"""
import os
import sys
import sqlite3
import tempfile
import unittest
from unittest import mock
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

import routers  # noqa: E402

_TMP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".tmp")
os.makedirs(_TMP, exist_ok=True)


class TestResolveRefEngines(unittest.TestCase):
    def test_local_returns_single(self):
        self.assertEqual(routers._resolve_ref_engines("local"), ["local"])

    def test_online_returns_single(self):
        self.assertEqual(routers._resolve_ref_engines("online"), ["online"])

    def test_auto_comfy_available_returns_local_first(self):
        with mock.patch("ai_local.comfy_available", return_value=True):
            self.assertEqual(routers._resolve_ref_engines("auto"), ["local", "online"])

    def test_auto_comfy_unavailable_returns_online_first(self):
        with mock.patch("ai_local.comfy_available", return_value=False):
            self.assertEqual(routers._resolve_ref_engines("auto"), ["online", "local"])

    def test_auto_comfy_probe_error_falls_back_local_first(self):
        # 探测异常（如 ai_local 导入失败）→ 默认本地优先，不崩溃
        with mock.patch("ai_local.comfy_available", side_effect=ImportError("boom")):
            self.assertEqual(routers._resolve_ref_engines("auto"), ["local", "online"])


class TestIsComfyUnavailable(unittest.TestCase):
    def test_connection_refused_is_true(self):
        self.assertTrue(routers._is_comfy_unavailable_error(
            RuntimeError("ComfyUI 请求失败(http://127.0.0.1:8188/prompt): "
                         "<urlopen error [WinError 10061] 由于目标计算机积极拒绝，无法连接。>")))

    def test_disconnect_timeout_is_true(self):
        self.assertTrue(routers._is_comfy_unavailable_error(
            RuntimeError("ComfyUI 断联（连续 6 次轮询失败，已等待 1526s）：请检查 ComfyUI 服务后重试")))

    def test_prompt_submit_refused_is_true(self):
        self.assertTrue(routers._is_comfy_unavailable_error(
            RuntimeError("ComfyUI /prompt 提交失败: 拒绝连接")))

    def test_insightface_missing_is_false(self):
        # 在线引擎同样依赖 insightface 提向量，缺失时不应降级（两路都会失败）
        self.assertFalse(routers._is_comfy_unavailable_error(
            RuntimeError("insightface 缺失：face_detector 未安装，无法提取 512 维向量")))

    def test_identity_incomplete_is_false(self):
        self.assertFalse(routers._is_comfy_unavailable_error(
            RuntimeError("角色身份卡不完整（服装/发型/体型均未填写）")))

    def test_prompt_empty_is_false(self):
        self.assertFalse(routers._is_comfy_unavailable_error(
            RuntimeError("prompt is empty")))


class TestRefTaskFallback(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db", dir=_TMP)
        os.close(fd)
        self.conn = sqlite3.connect(self.db)
        self.conn.row_factory = sqlite3.Row
        self.asset_id = "a1"
        self.project_id = "p1"
        self.task_id = "t1"
        self.conn.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, story_text TEXT)")
        self.conn.execute("INSERT INTO projects VALUES (?,?)", (self.project_id, "测试剧本"))
        self.conn.execute("CREATE TABLE assets (asset_id TEXT PRIMARY KEY, type TEXT, status TEXT)")
        self.conn.execute(
            "CREATE TABLE asset_ref_tasks ("
            " task_id TEXT PRIMARY KEY, asset_id TEXT, project_id TEXT,"
            " engine TEXT, img_cfg TEXT, status TEXT, error_message TEXT,"
            " progress REAL, render_plan TEXT, result_summary TEXT, finished_at INTEGER)")
        self.conn.commit()
        self.conn.execute("INSERT INTO assets VALUES (?,?,?)", (self.asset_id, "role", "pending"))
        self.conn.execute(
            "INSERT INTO asset_ref_tasks"
            " (task_id, asset_id, project_id, engine, img_cfg, status, progress)"
            " VALUES (?,?,?,?,?,?,?)",
            (self.task_id, self.asset_id, self.project_id, "auto", None, "queued", 0.0))
        self.conn.commit()
        self.portrait_engines = []
        self.refset_engines = []

    def tearDown(self):
        self.conn.close()
        try:
            os.remove(self.db)
        except OSError:
            pass

    def _fake_get_conn(self):
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _fake_fetch_one(conn, sql, params=()):
        row = conn.execute(sql, params or ()).fetchone()
        if row is None:
            return None
        return {k: row[k] for k in row.keys()}

    def _run(self, portrait_side_effect, refset_side_effect):
        emitter = mock.MagicMock()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(routers, "get_conn", side_effect=self._fake_get_conn))
            stack.enter_context(mock.patch.object(routers, "fetch_one", side_effect=self._fake_fetch_one))
            stack.enter_context(mock.patch("ai_local.comfy_available", return_value=True))
            stack.enter_context(mock.patch("features.get_identity_card",
                                          return_value={"outfit": "x", "hairstyle": "y", "body_type": "z"}))
            stack.enter_context(mock.patch("features.workflow_adapter.get_reference_workflow",
                                           return_value=None))
            stack.enter_context(mock.patch("progress.ProgressEmitter", return_value=emitter))
            stack.enter_context(mock.patch.object(routers, "_director_review_asset",
                                                 return_value={"passed": True, "summary": "ok", "checks": {}}))
            stack.enter_context(mock.patch("realtime.publish_director_notice", return_value=None))
            stack.enter_context(mock.patch("realtime.publish_director_review", return_value=None))
            stack.enter_context(mock.patch("features.generate_standard_portrait",
                                           side_effect=portrait_side_effect))
            stack.enter_context(mock.patch("features.generate_reference_set",
                                           side_effect=refset_side_effect))
            routers._process_ref_task(self.task_id, self.asset_id, self.project_id)
        # 重新连库读取最终状态
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        row = c.execute("SELECT status, error_message FROM asset_ref_tasks WHERE task_id=?",
                        (self.task_id,)).fetchone()
        c.close()
        return row["status"], row["error_message"]

    def _portrait_recorder(self, fail_engine, fail_msg):
        def _fake(asset_id, emitter=None, workflow=None, engine="local", img_cfg=None):
            self.portrait_engines.append(engine)
            if engine == fail_engine:
                raise RuntimeError(fail_msg)
            return ("rid", "/file?name=sp.png", False, {"model": engine})
        return _fake

    def _refset_recorder(self):
        def _fake(asset_id, emitter=None, workflow=None, engine="local", img_cfg=None):
            self.refset_engines.append(engine)
            return {"plans": [{"model": engine}]}
        return _fake

    def test_auto_local_fail_falls_back_online_success(self):
        # 本地失败（ComfyUI 拒绝连接）→ 降级在线成功；整套在线重跑（标准肖像 + 4 张）
        portrait = self._portrait_recorder("local",
            "ComfyUI 请求失败(http://127.0.0.1:8188/prompt): <urlopen error [WinError 10061] 拒绝连接>")
        refset = self._refset_recorder()
        status, err = self._run(portrait, refset)
        self.assertEqual(status, "succeeded")
        self.assertIsNone(err)
        self.assertEqual(self.portrait_engines, ["local", "online"])
        self.assertEqual(self.refset_engines, ["online"])  # local 在肖像阶段即失败，未到参考图集

    def test_auto_both_engines_fail_reports_summary(self):
        # 本地 ComfyUI 失败 + 在线 401 → 汇总双失败，status=failed
        def portrait(asset_id, emitter=None, workflow=None, engine="local", img_cfg=None):
            self.portrait_engines.append(engine)
            if engine == "local":
                raise RuntimeError("ComfyUI 请求失败: 拒绝连接")
            raise RuntimeError("在线引擎返回 401 Unauthorized（API Key 无效）")
        status, err = self._run(portrait, self._refset_recorder())
        self.assertEqual(status, "failed")
        self.assertIn("双引擎均失败", err)
        self.assertIn("401", err)

    def test_business_error_not_fallback(self):
        # 本地 insightface 缺失（业务/本地依赖错误）→ 不降级，直接失败
        def portrait(asset_id, emitter=None, workflow=None, engine="local", img_cfg=None):
            self.portrait_engines.append(engine)
            raise RuntimeError("insightface 缺失：face_detector 未安装，无法提取 512 维向量")
        status, err = self._run(portrait, self._refset_recorder())
        self.assertEqual(status, "failed")
        self.assertEqual(self.portrait_engines, ["local"])  # 没有切到 online
        self.assertIn("insightface", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
