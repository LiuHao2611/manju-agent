# -*- coding: utf-8 -*-
"""QQ 对外生图端点 POST /api/v1/qq/image-generate 验收。

用独立临时库（server/.tmp/*.db）跑 TestClient：
  * 不碰用户真实库（image_tasks 走临时库）；
  * 不依赖真实 ComfyUI —— 任务入队后立即取消并删除，避免后台 worker
    真的拿去跑采样（那会占用 GPU 几分钟）。
  * settings（含 t2iTemplates / qq.imageDefaults）读真实库；用例仅把 qq.imageDefaults
    临时指向本机真实模板，结束还原，不污染 t2iTemplates。

覆盖：
  1) 空提示词 → 400
  2) 本地通道正忙 → 409 IMG_BUSY，且**不取消别人正在跑的任务**
  3) 正常入队 → 返回 task_id，params 标记 channel=qq
  4) 无有效模板 → 422 IMG_NO_TEMPLATE（绝不以 SD1.5 兜底出废图）
  5) 配了模板 → steps/cfg/尺寸取模板自带值（防蒸馏模型被硬套 20/7.0 采样发散）
"""
import json
import os
import sqlite3
import sys
import tempfile

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB

import db  # noqa: E402
db.init_db()

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
QQ_GEN = "/api/v1/qq/image-generate"
_created = []


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_db():
    """确保本模块 image_tasks 落在独立临时库。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


@pytest.fixture(scope="module", autouse=True)
def _seed_qq_defaults():
    """在隔离库写入一个测试模板 + QQ 默认，避免依赖真实库/真实 ComfyUI 模板。

    测试进程内 settings 落在临时库（MANJU_DB_PATH），与运行中的 7788 真实库隔离，
    PATCH 不会污染线上配置。
    """
    tpl = {
        "id": "tpl_test_local", "name": "测试本地模板", "mode": "custom",
        "steps": 8, "cfg": 1.0, "width": 1280, "height": 720,
        "negative": "", "scene": "t2i", "workflow": {},
    }
    client.patch("/api/v1/settings", json={"t2iTemplates": [tpl]})
    client.patch("/api/v1/settings", json={"qq.imageDefaults": {
        "template_id": "tpl_test_local", "enhance": False, "orchestrator": "none",
    }})
    yield


@pytest.fixture(autouse=True)
def _cleanup_tasks():
    """用例结束后取消并删除本用例入队的任务，避免 worker 真跑 ComfyUI。"""
    _created.clear()
    yield
    conn = _conn()
    try:
        for tid in _created:
            conn.execute("UPDATE image_tasks SET status='cancelled' WHERE task_id=?", (tid,))
            conn.execute("DELETE FROM image_tasks WHERE task_id=?", (tid,))
        conn.execute("DELETE FROM image_tasks WHERE task_id='busy_task_1'")
        conn.commit()
    finally:
        conn.close()


def _conn():
    return sqlite3.connect(_DB)


def _task_row(tid):
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        r = conn.execute("SELECT * FROM image_tasks WHERE task_id=?", (tid,)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def _insert_busy_local_task():
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO image_tasks(task_id, prompt, params, source, status, type, created_at) "
            "VALUES('busy_task_1','QQ_BUSY_probe','{}','local','running','t2i_local',0)")
        conn.commit()
    finally:
        conn.close()


# ---------------- 入参校验 ----------------

def test_empty_prompt_rejected():
    r = client.post(QQ_GEN, json={"prompt": "   "})
    assert r.status_code == 400, r.text


# ---------------- §7.1 本地独占：忙时拒绝，而不是取消别人 ----------------

def test_busy_returns_409_and_enqueues_nothing():
    _insert_busy_local_task()
    r = client.post(QQ_GEN, json={"prompt": "a cat"})
    assert r.status_code == 409, r.text
    assert "正忙" in json.dumps(r.json(), ensure_ascii=False)

    conn = _conn()
    try:
        n = conn.execute("SELECT COUNT(*) FROM image_tasks WHERE prompt='a cat'").fetchone()[0]
        busy = conn.execute("SELECT status FROM image_tasks WHERE task_id='busy_task_1'").fetchone()
    finally:
        conn.close()
    assert n == 0, "忙时不应入队新任务"
    assert busy and busy[0] == "running", "忙时不得取消别人正在跑的任务"


# ---------------- 正常入队 ----------------

def test_enqueue_marks_channel_qq_and_returns_task_id():
    r = client.post(QQ_GEN, json={"prompt": "a tiny orange cat"})
    assert r.status_code == 200, r.text
    tid = (r.json().get("data") or {}).get("task_id")
    assert tid, r.text
    _created.append(tid)

    row = _task_row(tid)
    assert row is not None
    assert row["source"] == "local"
    assert row["type"] == "t2i_local"
    params = json.loads(row["params"] or "{}")
    assert params.get("channel") == "qq", "任务应标记来源 qq"


# ---------------- 无模板必须报错，不得退化为 SD1.5 ----------------

def test_no_template_is_rejected():
    """未配置/模板不存在 → 422 IMG_NO_TEMPLATE，绝不退化为 SD1.5 内置流程。"""
    before = (client.get("/api/v1/settings").json()["data"]["settings"].get("qq.imageDefaults") or {})
    client.patch("/api/v1/settings", json={"qq.imageDefaults": {}})
    try:
        r = client.post(QQ_GEN, json={"prompt": "a cat"})
        assert r.status_code == 422, r.text
        assert r.json().get("code") == 20025, "应为 IMG_NO_TEMPLATE"
    finally:
        client.patch("/api/v1/settings", json={"qq.imageDefaults": before})


# ---------------- 配模板时取模板自带值 ----------------

def test_template_defaults_are_used_not_hardcoded():
    """配了模板时取模板自带 steps/cfg（蒸馏模型自带 steps=8、cfg=1.0），
    硬套 20/7.0 会采样发散出废图。"""
    tpls = (client.get("/api/v1/settings").json()["data"]["settings"].get("t2iTemplates") or [])
    real = [t for t in tpls if isinstance(t, dict) and t.get("id")]
    if not real:
        pytest.skip("本机无模板")
    t = real[0]
    r = client.post(QQ_GEN, json={"prompt": "a cat", "template_id": t["id"]})
    assert r.status_code == 200, r.text
    tid = (r.json().get("data") or {}).get("task_id")
    _created.append(tid)

    params = json.loads(_task_row(tid)["params"] or "{}")
    if t.get("steps"):
        assert params["steps"] == t["steps"], "应取模板自带 steps"
    if t.get("cfg"):
        assert params["cfg"] == t["cfg"], "应取模板自带 cfg"
