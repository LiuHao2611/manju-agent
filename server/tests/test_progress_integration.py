# -*- coding: utf-8 -*-
"""ProgressEmitter → DB steps_json 持久化集成测试（设计文档 §4.2 轮询回显数据源）。

机器判定：断言 steps_json 实际写入 generation_tasks，供前端 listTasks 轮询回显真实步骤。
使用临时 MANJU_DB_PATH，不污染真实库。
"""
import json
import os
import sys

import pytest


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.sqlite")
    monkeypatch.setenv("MANJU_DB_PATH", db_path)
    sys.modules.pop("db", None)
    import db
    db.init_db()
    _c = db.get_conn()
    db._migrate(_c)
    _c.close()
    return db


def test_emitter_persists_steps_json_on_done(tmp_db):
    db = tmp_db
    conn = db.get_conn()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("INSERT INTO generation_tasks (task_id, segment_id, local_task_id, pre_auth_id, status) VALUES (?,?,?,?,?)", ("gt1", "seg1", "lt1", "pa1", "queued"))
    conn.commit()

    from progress import ProgressEmitter
    em = ProgressEmitter("gt1", trace_id="a" * 32,
                         steps=["组装 workflow", "提交 ComfyUI", "生成中", "品控"], db_persist=True)
    em.step(0, "组装 workflow", model="ComfyUI")
    em.step(1, "提交 ComfyUI", model="ComfyUI")
    em.step(2, "生成中")
    em.done(result="/file/x.mp4")

    conn2 = db.get_conn()
    row = db.fetch_one(conn2, "SELECT steps_json FROM generation_tasks WHERE task_id=?", ("gt1",))
    assert row is not None and row["steps_json"]
    sj = json.loads(row["steps_json"])
    assert sj["cursor"] == 2
    assert sj["status"] == "done"
    assert sj["steps"][2] == "生成中"
    assert sj["model"] == "ComfyUI"
    assert "progress" in sj
    assert sj["progress"] == pytest.approx(1.0)


def test_emitter_persists_fail_reason(tmp_db):
    db = tmp_db
    conn = db.get_conn()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("INSERT INTO generation_tasks (task_id, segment_id, local_task_id, pre_auth_id, status) VALUES (?,?,?,?,?)", ("gt2", "seg2", "lt2", "pa2", "queued"))
    conn.commit()

    from progress import ProgressEmitter
    em = ProgressEmitter("gt2", trace_id="b" * 32, steps=["a", "b"], db_persist=True)
    em.step(0)
    em.fail("运动检测未通过（静态画面）")

    conn2 = db.get_conn()
    row = db.fetch_one(conn2, "SELECT steps_json FROM generation_tasks WHERE task_id=?", ("gt2",))
    sj = json.loads(row["steps_json"])
    assert sj["status"] == "failed"
    assert sj["reason"] == "运动检测未通过（静态画面）"


def test_emitter_progress_column_present_after_migrate(tmp_db):
    """§4.2 持久化列存在性（迁移幂等补齐）。"""
    import sqlite3
    conn = sqlite3.connect(tmp_db.DB_PATH)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(generation_tasks)")]
    conn.close()
    assert "steps_json" in cols
