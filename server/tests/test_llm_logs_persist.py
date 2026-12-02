#!/usr/bin/env python3
"""LLM 调用日志「完整后台执行」回归测试（2026-09-18 根治）。

背景：模型调用日志侧边栏是前端唯一能查看后台执行情况的地方。
此前两个缺陷：
  ① llm_logs.log_event 只 WS 广播不落库 → steps_json 恒空，
     刷新后侧边栏详情丢失全部后台执行步骤；
  ② routers._process_ref_task 在导演校验不通过（review 分支）时漏调用
     update_llm_log 收尾 → 参考图已生成但侧边栏该记录永久 running。

覆盖：
  ① log_event 落库 steps_json（追加、不重复），start→steps→done 全链可恢复；
  ② update_llm_log 终态写 ended_at（不再悬挂 running）；
  ③ _process_ref_task review 分支（passed=False）对 llm 日志补 done 收尾，
     output 带校验结论；
  ④ 参考图 start_llm_log 携带非空 prompt（详情区有内容）。

隔离方案（2026-09-18 实测踩坑）：
  全量环境下 test_creative_dictionary 等会 del sys.modules["db"] 并重新加载
  指向临时库的 db 模块，导致「本文件模块级 import db 的对象」与
  「llm_logs 函数内 from db import get_conn 运行时解析的对象」不一致，
  落库位置漂移（row=None / 表已存在）。
  根治：setUp 期间用自建 fake db 模块**占住 sys.modules["db"]**（llm_logs
  仅依赖 db.get_conn，fake 提供 DB_PATH + get_conn 即可），tearDown 还原。
  这样无论真实 db 模块被谁重载/替换，llm_logs 在测试期间拿到的都是 fake。
"""
import os
import sqlite3
import sys
import unittest
from unittest import mock

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # server/
sys.path.insert(0, SERVER)

import llm_logs                                    # noqa: E402
import realtime                                    # noqa: E402
import features                                    # noqa: E402
import routers                                     # noqa: E402

_SCHEMA = """
CREATE TABLE llm_call_logs (
    id TEXT PRIMARY KEY, trace_id TEXT, kind TEXT, op_label TEXT,
    op_key TEXT, project_id TEXT, parent_id TEXT, provider TEXT,
    model TEXT, status TEXT, retry_count INTEGER DEFAULT 0,
    prompt_text TEXT, started_at INTEGER, updated_at INTEGER,
    steps_json TEXT, output_text TEXT, reasoning_text TEXT,
    error_text TEXT, duration_ms INTEGER, ended_at INTEGER, retry_of TEXT
);
"""


class _FakeDB:
    """最小 db 模块替身：仅暴露 llm_logs 用到的 DB_PATH + get_conn。"""

    DB_PATH = None

    def get_conn(self):
        c = sqlite3.connect(self.DB_PATH)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c


class LlmLogsPersistTest(unittest.TestCase):
    """① ② log_event 落库 + 终态收尾（fake db 模块 + 临时文件库）。"""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._path = self._tmp.name
        self._tmp.close()
        self._fake = _FakeDB()
        self._fake.DB_PATH = self._path
        _c0 = self._fake.get_conn()
        try:
            _c0.executescript(_SCHEMA)
            _c0.commit()
        finally:
            _c0.close()
        # 占住 sys.modules["db"]：llm_logs 函数内 from db import get_conn 必然命中 fake
        self._orig_db = sys.modules.get("db")
        sys.modules["db"] = self._fake
        self.addCleanup(self._restore)

    def _restore(self):
        if self._orig_db is not None:
            sys.modules["db"] = self._orig_db
        else:
            sys.modules.pop("db", None)
        if os.path.exists(self._path):
            try:
                os.unlink(self._path)
            except Exception:
                pass

    def _row(self, log_id):
        c = self._fake.get_conn()
        try:
            return c.execute("SELECT * FROM llm_call_logs WHERE id=?", (log_id,)).fetchone()
        finally:
            c.close()

    def test_log_event_persists_steps_json_then_done(self):
        log_id = llm_logs.start_llm_log(
            kind="refimage", op_label="参考图 · 程晴", project_id="p1",
            provider="在线模型", model="在线模型",
            prompt="角色参考图链式生成（引擎=在线模型）：基础设定图 → 定妆照 → …")
        llm_logs.log_event(log_id, "⏳ 请求已发出（provider=online model=doubao），等待模型响应…")
        llm_logs.log_event(log_id, "生成基础设定图")
        llm_logs.log_event(log_id, "生成定妆照")
        row = self._row(log_id)
        steps = row["steps_json"]
        import json as _json
        arr = _json.loads(steps)
        self.assertEqual(len(arr), 3)
        self.assertEqual(arr[0], "⏳ 请求已发出（provider=online model=doubao），等待模型响应…")
        self.assertEqual(arr[-1], "生成定妆照")
        self.assertEqual(row["status"], "running")
        # 终态：done + ended_at 落库，不再悬挂 running
        llm_logs.update_llm_log(log_id, status="done", output="512 向量缺失：back_full")
        row2 = self._row(log_id)
        self.assertEqual(row2["status"], "done")
        self.assertIsNotNone(row2["ended_at"])
        self.assertEqual(row2["output_text"], "512 向量缺失：back_full")

    def test_log_event_appends_without_duplicate(self):
        log_id = llm_logs.start_llm_log(kind="nine", op_label="九域分析", project_id="p1")
        for _ in range(3):
            llm_logs.log_event(log_id, "同一步骤")
        import json as _json
        arr = _json.loads(self._row(log_id)["steps_json"])
        self.assertEqual(len(arr), 3)

    def test_log_event_unknown_id_is_noop(self):
        # 旁路纪律：不存在的 log_id 不应抛错
        llm_logs.log_event("no-such-id", "某步骤")
        llm_logs.update_llm_log("no-such-id", status="done")


class ProcessRefTaskReviewTerminationTest(unittest.TestCase):
    """③ ④ _process_ref_task review 分支补 LLM 日志收尾 + start 带 prompt。"""

    def setUp(self):
        self.llm_updates = []   # (kwargs,) 记录 update_llm_log 调用
        self.llm_starts = []    # 记录 start_llm_log kwargs
        self._n = mock.patch.object(realtime, "publish_director_notice", lambda *a, **k: None)
        self._r = mock.patch.object(realtime, "publish_director_review", lambda *a, **k: None)
        self._n.start(); self._r.start()
        self.addCleanup(self._n.stop); self.addCleanup(self._r.stop)

        def _fake_start(**kw):
            self.llm_starts.append(kw)
            return "ref-log-001"

        def _fake_update(log_id, **kw):
            self.llm_updates.append((log_id, kw))

        self._su = mock.patch.object(llm_logs, "start_llm_log", side_effect=_fake_start)
        self._uu = mock.patch.object(llm_logs, "update_llm_log", side_effect=_fake_update)
        self._su.start(); self._uu.start()
        self.addCleanup(self._su.stop); self.addCleanup(self._uu.stop)

        # 真实 ProgressEmitter 需要 realtime.publish，注入 noop（与现有 emitter 测试一致）
        self._pub = mock.patch.object(realtime, "publish", lambda *a, **k: None)
        self._pub.start()
        self.addCleanup(self._pub.stop)

    def test_review_branch_terminates_llm_log(self):
        fake_conn = mock.MagicMock()

        def _fake_fetch_one(conn, sql, params=()):
            s = sql
            if "asset_ref_tasks" in s:
                return {"engine": "online", "img_cfg": None}
            if "FROM assets" in s and "name" in s:
                return {"name": "程晴"}
            if "FROM projects" in s:
                return {}
            if "SELECT type FROM assets" in s:
                return {"type": "role"}
            return {}

        def _fake_chain(asset_id, emitter=None, engine=None, img_cfg=None):
            if emitter:
                emitter.step(0, "生成基础设定图", model="在线模型")
            return {
                "items": [{"ref_kind": "standard_portrait", "image_url": "http://x/p.png"},
                          {"ref_kind": "back_full", "image_url": "http://x/b.png"}],
                "failed": [],
                "plans": [{"engine": engine, "model": "doubao-seedream-5-0-260128"}],
            }

        with mock.patch.object(routers, "get_conn", return_value=fake_conn), \
             mock.patch.object(routers, "fetch_one", side_effect=_fake_fetch_one), \
             mock.patch.object(features, "get_identity_card",
                               return_value={"outfit": "藏青中山装", "hairstyle": "背头",
                                             "body_type": "高瘦"}), \
             mock.patch.object(features, "generate_reference_chain", side_effect=_fake_chain), \
             mock.patch.object(routers, "_director_review_asset",
                               return_value={"passed": False,
                                             "summary": "512 向量缺失：back_full"}):
            routers._process_ref_task("task_review", "asset_review", "proj_review")

        # start 必须带非空 prompt（详情区有内容，不再空壳）
        self.assertEqual(len(self.llm_starts), 1)
        self.assertTrue(self.llm_starts[0].get("prompt"))
        self.assertIn("链式生成", self.llm_starts[0]["prompt"])
        # review 分支必须补 done 收尾，output 带校验结论
        self.assertEqual(len(self.llm_updates), 1)
        log_id, kw = self.llm_updates[0]
        self.assertEqual(log_id, "ref-log-001")
        self.assertEqual(kw.get("status"), "done")
        self.assertIn("512 向量缺失", kw.get("output", ""))
        # 资产落 review、任务落 review（状态机不被 LLM 日志收尾破坏）
        calls = [str(c) for c in fake_conn.execute.call_args_list]
        self.assertTrue(any("status='review'" in c for c in calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
