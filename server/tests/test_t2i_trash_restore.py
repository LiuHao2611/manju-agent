#!/usr/bin/env python3
"""文生图「回收站」软删除/恢复/批量删除/彻底删除 · 机器判定单测。

覆盖（前端 T2iResultsPanel 依赖的后端契约）：
1. DELETE /api/v1/t2i/tasks/{id}（soft）→ 记录进入回收站(deleted=1)，从正常列表消失。
2. POST /api/v1/t2i/tasks/{id}/restore → 记录回到正常列表，从回收站消失。
3. POST /api/v1/t2i/tasks/batch-delete → 批量软删除进回收站。
4. DELETE /api/v1/t2i/tasks/{id}?permanent=1 → 彻底删除（DB 行不存在）。
"""
import os
import sys
import json
import time
import tempfile

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # manju_agent/server
sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB  # 必须在 import db 之前

import db  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_db():
    db.DB_PATH = _DB
    db.init_db()
    yield


import routers  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


def _items(r):
    return r.json()["data"]["items"]


def _insert(task_id, deleted=False):
    conn = db.get_conn()
    params = json.dumps({"prompt": "p", "width": 1024, "height": 1024})
    result = json.dumps({"images": [{"url": "/api/v1/t2i/files/x.png"}]})
    conn.execute(
        "INSERT INTO image_tasks(task_id, prompt, status, params, result, source, created_at, deleted_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (task_id, "p", "succeeded", params, result, "local", int(time.time()),
         int(time.time()) if deleted else None),
    )
    conn.commit()


def test_soft_delete_to_trash():
    _insert("soft1")
    r = client.delete("/api/v1/t2i/tasks/soft1")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["deleted"] is True
    # 正常列表不再出现
    ids = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks"))}
    assert "soft1" not in ids
    # 回收站出现
    trash = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks?deleted=1"))}
    assert "soft1" in trash


def test_restore_from_trash():
    _insert("rest1", deleted=True)
    r = client.post("/api/v1/t2i/tasks/rest1/restore")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["restored"] is True
    # 回到正常列表
    ids = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks"))}
    assert "rest1" in ids
    # 从回收站消失
    trash = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks?deleted=1"))}
    assert "rest1" not in trash


def test_batch_delete_to_trash():
    _insert("batch1")
    _insert("batch2")
    r = client.post("/api/v1/t2i/tasks/batch-delete", json={"task_ids": ["batch1", "batch2"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["deleted"] == 2
    trash = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks?deleted=1"))}
    assert {"batch1", "batch2"} <= trash


def test_permanent_delete():
    _insert("perm1")
    r = client.delete("/api/v1/t2i/tasks/perm1?permanent=1")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["permanent"] is True
    # 正常列表与回收站都不存在
    ids = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks"))}
    trash = {it["task_id"] for it in _items(client.get("/api/v1/t2i/tasks?deleted=1"))}
    assert "perm1" not in ids and "perm1" not in trash


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
