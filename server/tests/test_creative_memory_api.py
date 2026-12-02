# -*- coding: utf-8 -*-
"""记忆/笔记/搜索/仪表端点的 HTTP 集成验收（server/tests）。

用独立临时库 + FastAPI TestClient 覆盖 9 个新端点全链路往返：
  /creative/memory/core (GET/POST/DELETE)
  /creative/session/{sid}/notes (GET/POST) + /{note_id} (PUT/DELETE)
  /creative/session/{sid}/summary (POST)
  /creative/session/{sid}/context (GET)
  /creative/session/{sid}/compact (POST)
  /creative/session/search (GET)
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
import creative.sessions as S  # noqa: E402

client = TestClient(main.app)


@pytest.fixture()
def sid():
    conn = db.get_conn()
    try:
        S.ensure_session_tables(conn)
        s = S.create_session(conn, title="魔法少女测试会话")
        return s["session_id"]
    finally:
        conn.close()


def _j(r):
    assert r.status_code == 200, (r.status_code, r.text[:300])
    return r.json()


# ---- 核心永久记忆 ----
def test_core_memory_crud():
    assert _j(client.get("/api/v1/creative/memory/core"))["data"]["items"] == []
    b = _j(client.post("/api/v1/creative/memory/core", json={
        "block_id": "smoke_profile", "title": "偏好", "content": "电影感冷色调", "pinned": 1}))
    assert b["data"]["block"]["content"] == "电影感冷色调"
    items = _j(client.get("/api/v1/creative/memory/core"))["data"]["items"]
    assert any(i["block_id"] == "smoke_profile" for i in items)
    assert _j(client.delete("/api/v1/creative/memory/core/smoke_profile"))["data"]["deleted"] is True
    # 重复删除：幂等（deleted=False，不 500）
    assert _j(client.delete("/api/v1/creative/memory/core/smoke_profile"))["data"]["deleted"] is False


def test_core_empty_rejected():
    # 空内容 + 无标题 → 10017 4xx（不应回落 500）
    r = client.post("/api/v1/creative/memory/core", json={"block_id": "x"})
    assert r.status_code == 400 and r.json()["code"] == 10017


def test_core_missing_id_rejected():
    r = client.post("/api/v1/creative/memory/core", json={"content": "hi"})
    assert r.status_code == 400 and r.json()["code"] == 10019


# ---- 笔记 ----
def test_notes_crud_and_update(sid):
    n = _j(client.post("/api/v1/creative/session/%s/notes" % sid,
                       json={"content": "主角左眼有疤", "round_no": 2}))["data"]["note_id"]
    items = _j(client.get("/api/v1/creative/session/%s/notes" % sid))["data"]["items"]
    assert any(i["note_id"] == n for i in items)
    # 置顶切换（PUT）
    r = client.put("/api/v1/creative/session/%s/notes/%s" % (sid, n), json={"pinned": 1})
    assert r.status_code == 200
    items = _j(client.get("/api/v1/creative/session/%s/notes" % sid))["data"]["items"]
    assert items[0]["pinned"] == 1
    assert _j(client.delete("/api/v1/creative/session/%s/notes/%s" % (sid, n)))["data"]["deleted"] is True


def test_note_empty_rejected():
    r = client.post("/api/v1/creative/session/x/notes", json={"content": "   "})
    assert r.status_code == 400 and r.json()["code"] == 10018


# ---- 摘要 / 仪表 ----
def test_summary_set_and_context(sid):
    _j(client.post("/api/v1/creative/session/%s/summary" % sid, json={"summary": "已确定赛博朋克基调"}))
    st = _j(client.get("/api/v1/creative/session/%s/context" % sid))["data"]["stats"]
    assert st["summary_len"] == len("已确定赛博朋克基调")
    assert st["session_id"] == sid


def test_summary_empty_rejected():
    r = client.post("/api/v1/creative/session/x/summary", json={"summary": ""})
    assert r.status_code == 400 and r.json()["code"] == 10017


# ---- 压缩（force；空会话返回 400 业务校验而非 500；含上下文则 200）----
def test_compact_force_no_crash(sid):
    r = client.post("/api/v1/creative/session/%s/compact" % sid, json={"force": 1})
    # 空会话无上下文 → 400 BAD_PARAMS；有上下文（生成后）→ 200。两者都"不 500"即通过。
    assert r.status_code in (200, 400), (r.status_code, r.text[:200])
    if r.status_code == 200:
        assert "kept" in r.json()["data"]


# ---- 会话库全文搜索 ----
def test_session_search_by_title_and_content(sid):
    # 标题命中
    items = _j(client.get("/api/v1/creative/sessions/search?q=" + "魔法"))["data"]["items"]
    assert any(i["session_id"] == sid for i in items)
    # 无关词返回空 items（不 500）
    empty = _j(client.get("/api/v1/creative/sessions/search?q=" + "不存在的词xyz"))["data"]["items"]
    assert empty == []
    # 缺 q → 400
    assert client.get("/api/v1/creative/sessions/search").status_code == 400
