#!/usr/bin/env python3
"""t2i 润色开关 / 实时进度详情 / 停止卸载 / 资源独占 · 机器判定单测。

覆盖（对应需求）：
1. 数据库迁移：image_tasks 表含 progress_detail 列（实时进度落库）
2. POST /api/v1/t2i/generate：
   - 接受 polish 开关参数并入 params（False=原文本直出生图模型）
   - 资源独占：创建新任务前取消进行中/排队中的旧任务 + 调用 _stop_comfy_execution 卸载模型
3. GET  /api/v1/t2i/tasks/{task_id}：返回 progress_detail（前台实时进度/节点/模型）
4. POST /api/v1/t2i/tasks/{task_id}/stop：标记 cancelled + 调用 _stop_comfy_execution（从显存/内存卸载模型）
5. POST /api/v1/t2i/tasks/{task_id}/cancel：前端「暂停」按钮走本端点（t2iCancel），
   同样必须标记 cancelled + 调用 _stop_comfy_execution（点暂停即释放显存/内存）
"""
import os
import sys
import json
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
    """每个测试模块使用独立 sqlite：在测试运行时把 db.DB_PATH 指向本模块临时库。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


import routers  # noqa: E402
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)


def _insert_task(task_id, status="queued", progress_detail=None):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO image_tasks(task_id, prompt, negative_prompt, params, status, progress_detail, created_at, next_attempt_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (task_id, "p", "", "{}", status,
             json.dumps(progress_detail, ensure_ascii=False) if progress_detail is not None else None,
             int(db.time.time()), int(db.time.time())))
        conn.commit()
    finally:
        conn.close()


def test_01_db_has_progress_detail_column():
    """迁移保证：image_tasks 表必须有 progress_detail 列，否则实时进度无法落库/回传。"""
    conn = db.get_conn()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(image_tasks)").fetchall()]
    finally:
        conn.close()
    assert "progress_detail" in cols


def test_02_generate_accepts_polish_and_exclusive(monkeypatch):
    """润色开关入队 + 资源独占：新任务创建前取消旧任务并卸载模型。"""
    _insert_task("old_task_xxx", status="running")
    stop_calls = []
    monkeypatch.setattr(routers, "_stop_comfy_execution", lambda: stop_calls.append(1))

    resp = client.post("/api/v1/t2i/generate", json={
        "prompt": "一只猫在窗台",
        "polish": False,
        "count": 1,
        "width": 512, "height": 512,
        "steps": 5, "cfg": 7,
    })
    body = resp.json()
    assert resp.status_code == 200
    assert body.get("data", {}).get("task_id")
    tid = body["data"]["task_id"]

    conn = db.get_conn()
    try:
        row = conn.execute("SELECT params, status FROM image_tasks WHERE task_id=?", (tid,)).fetchone()
    finally:
        conn.close()
    assert row is not None
    params = json.loads(row[0])
    # polish=False 必须入 params：worker 读取后原文本直出生图模型
    assert params.get("polish") is False
    assert row[1] == "queued"

    # 资源独占：旧任务被取消，后台不存在新旧任务并发
    old = db.get_conn().execute("SELECT status FROM image_tasks WHERE task_id='old_task_xxx'").fetchone()
    assert old[0] == "cancelled"
    # 创建任务前调用了模型卸载（显存/内存释放）
    assert len(stop_calls) >= 1


def test_03_detail_returns_progress_detail():
    """任务详情必须回传 progress_detail，供前台实时渲染步骤/节点/模型/显存/耗时。"""
    detail = {
        "stage": "generating", "node": "KSampler（采样）", "percent": 42,
        "elapsed": 8, "model": "Realistic_Vision_V6.0", "image_index": 2, "image_total": 4,
    }
    _insert_task("task_prog_001", status="running", progress_detail=detail)
    resp = client.get("/api/v1/t2i/tasks/task_prog_001")
    body = resp.json()
    assert resp.status_code == 200
    got = body["data"]["task"].get("progress_detail")
    assert isinstance(got, dict)
    assert got.get("stage") == "generating"
    assert got.get("node") == "KSampler（采样）"
    assert got.get("percent") == 42


def test_04_stop_endpoint_unloads(monkeypatch):
    """停止端点：标记 cancelled + 调用 _stop_comfy_execution 卸载模型（释放硬件资源）。"""
    _insert_task("task_stop_001", status="running")
    stop_calls = []
    monkeypatch.setattr(routers, "_stop_comfy_execution", lambda: stop_calls.append(1))

    resp = client.post("/api/v1/t2i/tasks/task_stop_001/stop")
    body = resp.json()
    assert resp.status_code == 200
    assert body["data"].get("stopped") is True
    row = db.get_conn().execute("SELECT status FROM image_tasks WHERE task_id='task_stop_001'").fetchone()
    assert row[0] == "cancelled"
    # 停止即卸载模型：必须触发 _stop_comfy_execution（interrupt + free_memory）
    assert len(stop_calls) >= 1


def test_04b_cancel_endpoint_unloads(monkeypatch):
    """取消/暂停端点：标记 cancelled + 调用 _stop_comfy_execution 卸载模型（释放硬件资源）。

    前端文生图「暂停」按钮调 POST /t2i/tasks/{task_id}/cancel（src/api.js t2iCancel）。
    编译基线实现只把 image_tasks.status 置为 cancelled，既不中断 ComfyUI 也不卸载模型，
    表现为「点了暂停，后台采样照跑、显存不释放、电脑依旧卡」。本用例锁定该回归。
    """
    _insert_task("task_cancel_001", status="running")
    stop_calls = []
    monkeypatch.setattr(routers, "_stop_comfy_execution", lambda: stop_calls.append(1))

    resp = client.post("/api/v1/t2i/tasks/task_cancel_001/cancel")
    body = resp.json()
    assert resp.status_code == 200
    assert body["data"].get("cancelled") is True
    row = db.get_conn().execute(
        "SELECT status FROM image_tasks WHERE task_id='task_cancel_001'").fetchone()
    assert row[0] == "cancelled"
    # 暂停即卸载模型：必须触发 _stop_comfy_execution（interrupt + free_memory）
    assert len(stop_calls) >= 1


def test_05_worker_on_stage_writes_progress_detail(monkeypatch):
    """worker._serve_image_one 的 on_stage 回调必须把实时阶段详情写入 progress_detail，
    前台轮询任务详情即可拿到实时节点/模型/显存/耗时。"""
    import worker  # noqa: E402

    tid = "task_worker_001"
    _insert_task(tid, status="queued")

    def fake_txt2img_generate(*a, **kw):
        # 模拟生成过程中上报两个阶段（prompt 编排 → 生成中）
        kw["on_stage"]({"stage": "prompt", "polish": False, "orchestrator": "ollama"})
        kw["on_stage"]({"stage": "generating", "node": "KSampler（采样）", "percent": 50, "elapsed": 8,
                        "model": "Realistic_Vision_V6.0", "image_index": 1, "image_total": 1})
        kw["on_progress"](1, 1, "file:///tmp/t2i_test.png")
        return {
            "images": ["file:///tmp/t2i_test.png"],
            "prompt_used": "a cat on the windowsill",
            "negative_used": "",
            "orchestrator_used": "raw",
            "model": "Realistic_Vision_V6.0",
            "template": None,
            "note": "ok",
        }

    monkeypatch.setattr(worker, "txt2img_generate", fake_txt2img_generate)

    conn = db.get_conn()
    try:
        task = dict(conn.execute("SELECT * FROM image_tasks WHERE task_id=?", (tid,)).fetchone())
    finally:
        conn.close()
    worker._serve_image_one(task)

    row = db.get_conn().execute(
        "SELECT progress_detail, status FROM image_tasks WHERE task_id=?", (tid,)).fetchone()
    detail = json.loads(row[0])
    # on_stage 落库的是最后一个阶段（generating）
    assert detail.get("stage") == "generating"
    assert detail.get("node") == "KSampler（采样）"
    assert detail.get("percent") == 50
    # 任务正常收敛为 succeeded
    assert row[1] == "succeeded"


def test_06_resolve_polish_compat():
    """兼容修复：智能润色 enhance 与 词典润色 polish 任一开启即翻译，两者均关才原样直出。"""
    import ai_local  # noqa: E402
    # 默认组合 enhance=True, polish=False → 应翻译（旧实现被 polish 覆盖会错误返回 False）
    assert ai_local._resolve_polish(True, False) is True
    # 词典润色单独开启也生效
    assert ai_local._resolve_polish(False, True) is True
    # 两者都开 → 翻译
    assert ai_local._resolve_polish(True, True) is True
    # 两者都关 → 原样直出
    assert ai_local._resolve_polish(False, False) is False
    # polish 未显式传入（旧式调用）→ 跟随 enhance
    assert ai_local._resolve_polish(True, None) is True
    assert ai_local._resolve_polish(False, None) is False


def test_07_online_generate_writes_prompt_to_image_tasks(monkeypatch):
    """在线生图端点必须把 prompt/negative_prompt 写入 image_tasks。

    image_tasks.prompt 是 NOT NULL；早期实现漏传会触发
    "NOT NULL constraint failed: image_tasks.prompt" 500 错误。
    """
    import routers  # noqa: E402

    def fake_online(params):
        return {
            "images": [{"url": "https://example.com/online.png"}],
            "elapsed_ms": 123,
            "provider": params.get("provider"),
            "model": params.get("model"),
        }, None

    monkeypatch.setattr(routers, "online_generate_image", fake_online)

    resp = client.post("/api/v1/t2i/online/generate", json={
        "provider": "siliconflow",
        "apiBase": "https://api.siliconflow.cn/v1/images/generations",
        "apiKey": "sk-test-key",
        "model": "Kwai-Kolors/Kolors",
        "prompt": "一只柴犬",
        "negative": "低质量，模糊",
        "width": 64, "height": 64, "count": 1, "seed": 42,
    })
    body = resp.json()
    assert resp.status_code == 200
    tid = body["data"]["task_id"]

    row = db.get_conn().execute(
        "SELECT prompt, negative_prompt FROM image_tasks WHERE task_id=?", (tid,)).fetchone()
    assert row is not None
    assert row[0] == "一只柴犬"
    assert row[1] == "低质量，模糊"


def test_08_online_task_export_fetches_remote(monkeypatch):
    """在线生成任务的历史导出需支持远程图片（与本地任务体验一致）。"""
    import routers  # noqa: E402

    def fake_online(params):
        return {
            "images": [{"url": "https://example.com/online_export.png"}],
            "elapsed_ms": 50, "provider": "sf", "model": "m",
        }, None

    monkeypatch.setattr(routers, "online_generate_image", fake_online)

    class FakeResp:
        status_code = 200
        content = b"PNGDATA"
        headers = {"Content-Type": "image/png"}

    monkeypatch.setattr(routers.requests, "get", lambda url, timeout=30: FakeResp())

    resp = client.post("/api/v1/t2i/online/generate", json={
        "provider": "siliconflow",
        "apiBase": "https://api.siliconflow.cn/v1/images/generations",
        "apiKey": "sk-test", "model": "Kwai-Kolors/Kolors",
        "prompt": "a dog", "negative": "blur",
        "width": 64, "height": 64, "count": 1, "seed": 7,
    })
    tid = resp.json()["data"]["task_id"]

    ex = client.get(f"/api/v1/t2i/tasks/{tid}/export")
    assert ex.status_code == 200
    assert b"PNGDATA" in ex.content
