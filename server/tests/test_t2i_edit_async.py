"""图生图 /t2i/edit 异步化验收测试（端到端，依赖 7788 已运行新代码）。

验证点（对应需求：前台显示执行中 + 超时默认30分钟可调 + OOM/超时兜底）：
1. /t2i/edit 立即返回 task_id（不再同步返回 url），前端据此进入轮询/执行中。
2. 任务状态机收敛到终态（succeeded/failed/cancelled），不会卡死 300s 同步阻塞。
3. detail 端点返回 progress_msg 字段（前端执行中进度文案）。
4. timeout 参数被后端接受（默认 1800s，前端可调）。
"""
import base64
import time

import httpx
import pytest

BASE = "http://127.0.0.1:7788"
API = BASE + "/api/v1"

# 1x1 红色 PNG（最小合法图，避免真实出图依赖）
PNG_B64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mP8z8BQDwAE"
           "hQGAhKmMIQAAAABJRU5ErkJggg==")


def _png_bytes():
    return base64.b64decode(PNG_B64)


def _post_edit(timeout="30", **extra):
    files = {"image": ("t.png", _png_bytes(), "image/png")}
    data = {"mode": "img2img", "prompt": "test", "timeout": str(timeout)}
    data.update(extra)
    return httpx.post(API + "/t2i/edit", files=files, data=data, timeout=30)


def test_edit_returns_task_id():
    """异步化后必须返回 task_id，且不同步返回 url。"""
    r = _post_edit()
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["code"] == 0, j
    assert j["data"]["task_id"], "异步化后 /t2i/edit 必须返回 task_id"
    assert "url" not in j["data"], "不应再同步返回 url（已改为异步入队）"


def test_edit_timeout_param_accepted():
    """timeout 字段被后端接受（前端可调超时）。"""
    r = _post_edit(timeout="45")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["code"] == 0, j
    assert j["data"]["task_id"]


def test_edit_polls_to_terminal():
    """轮询任务直到终态收敛；过程应经历 running 且能读到 progress_msg。"""
    r = _post_edit(timeout="20")
    tid = r.json()["data"]["task_id"]

    deadline = time.time() + 150
    last = None
    saw_running = False
    while time.time() < deadline:
        rr = httpx.get(API + "/t2i/tasks/" + tid, timeout=10)
        assert rr.status_code == 200, rr.text
        t = rr.json()["data"]["task"]
        last = t
        # 校验 detail 返回 progress_msg 字段（前端执行中文案来源）
        assert "progress_msg" in t, "detail 必须返回 progress_msg"
        if t["status"] == "running":
            saw_running = True
        if t["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(2)
    else:
        pytest.fail("任务在 150s 内未收敛到终态（可能又卡死）")

    assert last["status"] in ("succeeded", "failed", "cancelled"), last
    # 若 ComfyUI 可达并出图则 succeeded；不可达/OOM 则 failed（兜底生效，未卡死）。
    # 至少应经历过 running（执行中可见），或已快速失败（ComfyUI 不可达时立即 failed）。
    if last["status"] != "succeeded":
        assert saw_running or last["status"] == "failed"
