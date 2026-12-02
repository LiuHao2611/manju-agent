#!/usr/bin/env python3
"""GET /api/v1/tasks/{task_id} 任务详情 · 机器判定单测。

编译版（_vendor/routers_compiled.py:1539）写的是
`if t: raise ApiError('任务不存在')` —— 找到任务反而报「不存在」（与之前
regenerate 那个反向条件同源），导致前端 pollTask 永远拿到 400，
把实际成功的任务误判为「任务不存在」失败。

本用例锁定 routers.py 覆盖版：存在时返回 200 + 数据，不存在才 400 NOT_FOUND。
"""
import os
import sys
import tempfile
import unittest

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402

db.DB_PATH = _DB
db.init_db()

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)


class TestTaskDetail(unittest.TestCase):
    def test_truly_missing_task_returns_404_not_found(self):
        r = client.get("/api/v1/tasks/this-id-does-not-exist")
        # ApiError('NOT_FOUND', ...) 在 ERROR_CODES 里映射到 HTTP 404 + 数字 code 40404
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json().get("code"), 40404)

    def test_existing_task_returns_200_with_data(self):
        conn = db.get_conn()
        try:
            # 先建 project + segment（满足 generation_tasks.segment_id 的外键）
            conn.execute(
                "INSERT INTO projects (project_id, user_id, name) VALUES (?,?,?)",
                ("proj-x", db.SINGLE_USER_ID, "t"),
            )
            conn.execute(
                'INSERT INTO segments (segment_id, project_id, "index", duration) '
                "VALUES (?,?,?,?)",
                ("seg-x", "proj-x", 1, 8),
            )
            conn.execute(
                "INSERT INTO generation_tasks (task_id, segment_id, local_task_id, "
                "status, model_id, pre_auth_id, cost_credits) "
                "VALUES (?,?,?,?,?,?,?)",
                ("test-task-existing-001", "seg-x", "loc-x",
                 "succeeded", "seedance-1-0-pro-fast-251015", "pa-x", 10),
            )
            conn.commit()
        finally:
            conn.close()
        r = client.get("/api/v1/tasks/test-task-existing-001")
        self.assertEqual(r.status_code, 200, r.text[:200])
        body = r.json()
        self.assertIn("data", body)
        self.assertEqual(body["data"]["task"]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
