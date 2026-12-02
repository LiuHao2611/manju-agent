# -*- coding: utf-8 -*-
"""文生图任务重试不触发 generation_logs 外键失败（FOREIGN KEY constraint failed）。

根因：handle_retry 对 image 任务复用 _task_log 写 generation_logs 表，
该表有 REFERENCES generation_tasks(task_id) 外键，而 image_tasks 的 task_id
不在 generation_tasks 中，导致 FOREIGN KEY constraint failed 并掩盖真实错误。

修复：handle_retry 对 image 任务跳过 _task_log（error_message 字段已足够）。
"""
import os
import sys
import sqlite3
import unittest
from unittest import mock

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

import worker


def _make_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""CREATE TABLE generation_tasks (
        task_id TEXT PRIMARY KEY,
        status TEXT NOT NULL DEFAULT 'queued',
        retry_count INTEGER NOT NULL DEFAULT 0,
        next_attempt_at TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE generation_logs (
        log_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES generation_tasks(task_id),
        level TEXT,
        message TEXT,
        trace_id TEXT
    )""")
    conn.execute("""CREATE TABLE image_tasks (
        task_id TEXT PRIMARY KEY,
        prompt TEXT,
        status TEXT NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued','running','succeeded','failed','cancelled','retrying')),
        retry_count INTEGER NOT NULL DEFAULT 0,
        next_attempt_at TIMESTAMP,
        error_message TEXT
    )""")
    return conn


class TestImageTaskRetryNoFK(unittest.TestCase):

    def setUp(self):
        self.conn = _make_db()
        # image task 的 task_id 不在 generation_tasks（模拟真实解耦场景）
        self.conn.execute(
            "INSERT INTO image_tasks (task_id, prompt, status) VALUES ('img1', 'test', 'queued')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    @mock.patch("worker.ws_publish")
    def test_retry_does_not_write_generation_logs(self, ws):
        task = {"task_id": "img1", "retry_count": 0}
        # 用瞬时错误（ComfyUI 未启动）触发重试路径；确定性错误（如"模型不存在"）
        # 会走「报错即停」直接 failed，不再进入重试分支，见 test_t2i_no_silent_error.py
        result = worker.handle_retry(
            self.conn, task,
            "本地 ComfyUI 未启动（http://127.0.0.1:8188），无法生成图像", is_image=True)
        self.assertEqual(result, "retrying")
        # generation_logs 无该 image task 记录
        rows = self.conn.execute(
            "SELECT COUNT(*) FROM generation_logs WHERE task_id='img1'").fetchone()[0]
        self.assertEqual(rows, 0)
        # image_tasks 状态正确更新为 retrying，error_message 保留真实错误
        row = self.conn.execute(
            "SELECT status, error_message FROM image_tasks WHERE task_id='img1'").fetchone()
        self.assertEqual(row["status"], "retrying")
        self.assertIn("ComfyUI 未启动", row["error_message"])

    @mock.patch("worker.ws_publish")
    def test_video_retry_still_writes_generation_logs(self, ws):
        """回归保护：video 任务仍正常写 generation_logs，不被误伤。"""
        self.conn.execute(
            "INSERT INTO generation_tasks (task_id, status) VALUES ('vid1', 'running')")
        self.conn.commit()
        task = {"task_id": "vid1", "retry_count": 0}
        result = worker.handle_retry(
            self.conn, task, "生成失败", is_image=False)
        self.assertEqual(result, "retrying")
        rows = self.conn.execute(
            "SELECT COUNT(*) FROM generation_logs WHERE task_id='vid1'").fetchone()[0]
        self.assertEqual(rows, 1)


if __name__ == "__main__":
    unittest.main()
