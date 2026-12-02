#!/usr/bin/env python3
"""在线/本地生成的历史与回收站分离 + 在线生成参数(seed/size/count)生效 · 机器判定单测。

覆盖：
1. GET /api/v1/t2i/tasks 支持 source 过滤：source=online 仅在线、source=local 仅本地、不传返回全部。
2. 回收站(deleted=1)同样按 source 分离。
3. 在线生成(openai 格式)请求体携带 size/count/seed：修复此前 seed 漏传、尺寸参数不落地的问题。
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
    """每个测试模块使用独立 sqlite：迁移会新增 source 列并迁移历史 online 任务。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


import routers  # noqa: E402
import main  # noqa: E402
import online_img_gen  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


def _items(r):
    return r.json()["data"]["items"]


def _insert(task_id, source, kind=None, deleted=False):
    conn = db.get_conn()
    params = json.dumps({"kind": kind} if kind else {})
    result = json.dumps({"images": ["x.png"]})
    conn.execute(
        "INSERT INTO image_tasks(task_id, prompt, status, params, result, source, created_at, deleted_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (task_id, "p", "succeeded", params, result, source, int(time.time()),
         int(time.time()) if deleted else None),
    )
    conn.commit()


def test_source_filter_online_vs_local():
    _insert("loc1", "local", None)
    _insert("on1", "online", "online")
    _insert("on2", "online", "online")
    # 不传 source：返回全部
    r = client.get("/api/v1/t2i/tasks")
    assert r.status_code == 200, r.text
    ids = {it["task_id"] for it in _items(r)}
    assert {"loc1", "on1", "on2"} <= ids
    # source=online：仅在线
    r = client.get("/api/v1/t2i/tasks?source=online")
    assert r.status_code == 200, r.text
    assert {it["task_id"] for it in _items(r)} == {"on1", "on2"}
    # source=local：仅本地
    r = client.get("/api/v1/t2i/tasks?source=local")
    assert r.status_code == 200, r.text
    assert {it["task_id"] for it in _items(r)} == {"loc1"}


def test_trash_source_filter():
    _insert("loc_d", "local", None, deleted=True)
    _insert("on_d", "online", "online", deleted=True)
    r = client.get("/api/v1/t2i/tasks?deleted=1&source=online")
    assert r.status_code == 200, r.text
    assert {it["task_id"] for it in _items(r)} == {"on_d"}
    r = client.get("/api/v1/t2i/tasks?deleted=1&source=local")
    assert {it["task_id"] for it in _items(r)} == {"loc_d"}


def test_online_seed_and_size_passed():
    captured = {}

    def fake_post(endpoint, data=None, headers=None, timeout=30):
        captured["endpoint"] = endpoint
        captured["body"] = data
        return json.dumps({"data": [{"url": "http://fake/img.png"}]})

    online_img_gen._http_post_json = fake_post
    out = online_img_gen.online_generate_image({
        "provider": "openai",
        "model": "some-model",
        "prompt": "t",
        "negative": "",
        "width": 800,
        "height": 600,
        "count": 2,
        "seed": 42,
        "apiKey": "k",
        "apiBase": "http://x",
    })
    images, err = out
    assert err is None, out
    assert isinstance(images, dict) and isinstance(images.get("images"), list) and len(images["images"]) >= 1
    body_raw = captured.get("body", {})
    if isinstance(body_raw, (bytes, str)):
        body = json.loads(body_raw)
    else:
        body = body_raw
    assert "/images/generations" in captured.get("endpoint", ""), captured
    assert body.get("seed") == 42, body  # 修复前 seed 漏传
    assert body.get("size") == "800x600", body  # 尺寸生效
    assert body.get("n") == 2, body  # 数量生效
