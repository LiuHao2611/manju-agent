# -*- coding: utf-8 -*-
"""projects 表 ai_model / engine 列迁移 · 机器判定单测。

背景（2026-08-29 实测复现）：分镜编排页选完「生成模型 / 生成引擎」保存走
PATCH /api/v1/projects/{id}，routers.patch_project 会写 projects.ai_model /
projects.engine；但历史库（如 server/_work_snapshot.db）的 projects 表从未建过
这两列，保存即 500 "no such column: ai_model"，用户看到「保存失败」且模型选不进去。

本用例锁定 db._migrate 必须为 projects 补齐 ai_model / engine 两列，
既覆盖全新库，也覆盖「旧库缺列 → 迁移补齐」这条真实故障路径。
"""
import os
import sys
import sqlite3
import tempfile
import unittest

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)

import db  # noqa: E402


def _cols(conn):
    return [r[1] for r in conn.execute("PRAGMA table_info(projects)")]


class _IsolatedDb(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db", dir=_TMP)
        os.close(fd)
        self._old_path = db.DB_PATH
        db.DB_PATH = self.db_path

    def tearDown(self):
        db.DB_PATH = self._old_path
        try:
            os.remove(self.db_path)
        except OSError:
            pass


class TestFreshDbHasColumns(_IsolatedDb):
    def test_init_db_creates_ai_model_and_engine(self):
        """全新库经 init_db 后，projects 必须含 ai_model / engine。"""
        db.init_db()
        conn = db.get_conn()
        try:
            cols = _cols(conn)
        finally:
            conn.close()
        self.assertIn("ai_model", cols)
        self.assertIn("engine", cols)


class TestLegacyDbIsMigrated(_IsolatedDb):
    def test_missing_columns_are_added(self):
        """历史库缺列时，init_db 必须把 ai_model / engine 补上（否则保存 500）。"""
        conn = sqlite3.connect(self.db_path)
        # 模拟旧版 projects 表：只有主键与名称，完全没有 ai_model / engine
        conn.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, name TEXT)")
        conn.commit()
        before = _cols(conn)
        conn.close()
        self.assertNotIn("ai_model", before)   # 前置条件：确实缺列
        self.assertNotIn("engine", before)

        db.init_db()

        conn = db.get_conn()
        try:
            after = _cols(conn)
        finally:
            conn.close()
        self.assertIn("ai_model", after)
        self.assertIn("engine", after)


if __name__ == "__main__":
    unittest.main()
