# -*- coding: utf-8 -*-
"""§6.6 / M6：达追问轮次上限时保留「仍要追问」覆盖入口（force 标志）。

机器判定：
- can_refine 默认仍硬拦截（保护多轮失忆修复，test_can_refine_guards 不变式不被破坏）；
- can_refine(force=True) 达上限时放行并带软提示；
- 端点 /refine 带 force=true 时不再返回 REFINE_LIMIT，正常启动（run_refine_async mock 为 no-op）。
"""
import os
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
P = "/api/v1/creative"


@pytest.fixture(scope="module", autouse=True)
def _isolate_db():
    db.DB_PATH = _DB
    db.init_db()
    yield


def _make_done_at_limit():
    from creative import sessions as CS, agent as CA
    conn = db.get_conn()
    s = CS.create_session(conn, title="达上限会话", mode="主题",
                          input_data={"text": "x"})
    sid = s["session_id"]
    CS.update_session(conn, sid, status=CS.STATUS_DONE,
                      round_no=CA.MAX_REFINE_ROUNDS)
    return sid


def test_can_refine_hard_limit_default_unchanged():
    """默认（无 force）达上限仍须硬拦截，安全不变式不被破坏。"""
    from creative import agent as CA
    sid = _make_done_at_limit()
    conn = db.get_conn()
    ok, reason = CA.can_refine(conn, sid)
    assert (not ok) and ("轮次上限" in reason), "默认仍须硬拦截（安全不变式）"


def test_can_refine_force_override_at_limit():
    """force=True 达上限时放行「仍要追问」，并带软提示。"""
    from creative import agent as CA
    sid = _make_done_at_limit()
    conn = db.get_conn()
    ok, reason = CA.can_refine(conn, sid, force=True)
    assert ok, "force=True 须放行「仍要追问」"
    assert "仍要追问" in reason, "软提示须含「仍要追问」引导"


def test_refine_endpoint_force_bypasses_limit(monkeypatch):
    """端点层：无 force 拒绝；force=true 正常启动（不依赖真实 LLM）。"""
    import creative.agent as CA
    monkeypatch.setattr(CA, "run_refine_async", lambda *a, **k: None)
    sid = _make_done_at_limit()

    r0 = client.post(P + "/session/%s/refine" % sid, json={"text": "改红色"})
    assert (r0.status_code != 200) or (r0.json().get("code") != 0), "无 force 须拒绝"

    r1 = client.post(P + "/session/%s/refine" % sid,
                     json={"text": "改红色", "force": True})
    assert (r1.status_code == 200) and (r1.json().get("code") == 0), \
        "force=true 须放行并启动"
