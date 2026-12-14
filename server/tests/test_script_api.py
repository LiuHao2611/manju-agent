# -*- coding: utf-8 -*-
"""SPEC-DEV-001 T4：script 路由层 HTTP 验收（TestClient + 独立临时库）。

为什么必须有这一层：T3 的 pytest 全程单连接，`get_conn()` 不自动提交的缺陷
在里面完全测不出来（写操作在同一连接内可读，close 后回滚）。本文件的每一条
写断言都用**新连接**复查落库，专门锁死「路由层漏 commit」回归。

覆盖：
  1. tree 首次进入自建季/集，且**跨连接可见**（= 已提交）
  2. 建集 / 建场 / 建台词（est_secs>0）全链落库
  3. patch 生效、drop 返回 dropped 且新连接查得到状态
  4. 锁定集：建场/改名 409 + SCRIPT_LOCKED(20051)，解锁后恢复
  5. legacy 项目：tree 与建集一律 409 + SCRIPT_STRUCTURE_ONLY_V2(20052)，且不产生季
  6. 404 码：集 40423 / 场 40424 / 台词 40425
  7. 参数守卫：season_id 缺失、跨项目 season_id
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
P = "/api/v1"


def _new_conn():
    conn = db.get_conn()
    conn.row_factory = __import__("sqlite3").Row
    return conn


def _fresh_rows(sql, args=()):
    """新连接查询：能查到 = 写端点确实 commit 了。"""
    conn = _new_conn()
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _mk_project(pid, legacy=False):
    conn = _new_conn()
    try:
        conn.execute("INSERT OR IGNORE INTO users (user_id, nickname) VALUES ('u_api', 'API测试')")
        conn.execute(
            "INSERT INTO projects (project_id, user_id, name, content_structure) VALUES (?,?,?,?)",
            (pid, "u_api", "API " + pid, "legacy" if legacy else "v2"),
        )
        conn.commit()
    finally:
        conn.close()


def _call(method, path, body=None):
    fn = getattr(client, method)
    r = fn(P + path, json=body) if body is not None else fn(P + path)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {"raw": r.text}


def _code(payload):
    return payload.get("code")


@pytest.fixture(scope="module", autouse=True)
def _init():
    db.DB_PATH = _DB
    db.init_db()
    yield
    try:
        os.unlink(_DB)
    except OSError:
        pass


def test_tree_autocreate_is_committed():
    _mk_project("p_tree")
    st, r = _call("get", "/projects/p_tree/script/tree")
    assert st == 200 and _code(r) == 0
    seasons = r["data"]
    assert len(seasons) == 1 and len(seasons[0]["episodes"]) == 1
    # 关键：新连接可见 → 路由层提交生效
    rows = _fresh_rows("SELECT season_id FROM script_seasons WHERE project_id='p_tree'")
    assert len(rows) == 1
    eps = _fresh_rows("SELECT episode_id FROM script_episodes WHERE season_id=?", (rows[0]["season_id"],))
    assert len(eps) == 1


def test_full_chain_persists():
    _mk_project("p_chain")
    sid = _call("get", "/projects/p_chain/script/tree")[1]["data"][0]["season_id"]

    st, r = _call("post", "/projects/p_chain/script/episodes", {"season_id": sid, "count": 2})
    assert st == 200 and len(r["data"]) == 2
    ep = r["data"][0]["episode_id"]
    assert len(_fresh_rows("SELECT 1 FROM script_episodes WHERE season_id=?", (sid,))) == 3

    st, r = _call("post", "/script/episodes/%s/scenes" % ep,
                  {"location": "山门", "time_of_day": "日", "summary": "入门试炼"})
    assert st == 200 and r["data"]["index"] == 1
    scid = r["data"]["scene_id"]

    st, r = _call("post", "/script/scenes/%s/lines" % scid,
                  {"kind": "dialogue", "text": "弟子拜见师尊", "emotion": "敬"})
    assert st == 200
    line = r["data"]
    assert line["est_secs"] > 0 and line["index"] == 1
    row = _fresh_rows("SELECT est_secs FROM script_lines WHERE line_id=?", (line["line_id"],))
    assert row and row[0]["est_secs"] > 0

    st, r = _call("patch", "/script/lines/%s" % line["line_id"], {"text": "弟子拜见师尊！", "emotion": "激动"})
    assert st == 200 and r["data"]["text"] == "弟子拜见师尊！"

    st, r = _call("post", "/script/lines/%s/drop" % line["line_id"], {})
    assert st == 200 and r["data"]["status"] == "dropped"
    row = _fresh_rows("SELECT status FROM script_lines WHERE line_id=?", (line["line_id"],))
    assert row[0]["status"] == "dropped"


def test_lock_guard_and_unlock():
    _mk_project("p_lock")
    sid = _call("get", "/projects/p_lock/script/tree")[1]["data"][0]["season_id"]
    ep = _call("get", "/projects/p_lock/script/tree")[1]["data"][0]["episodes"][0]["episode_id"]

    assert _call("patch", "/script/episodes/%s" % ep, {"locked": True})[0] == 200
    st, r = _call("post", "/script/episodes/%s/scenes" % ep, {"location": "锁后"})
    assert st == 409 and _code(r) == 20051
    st, r = _call("patch", "/script/episodes/%s" % ep, {"title": "锁后改名"})
    assert st == 409 and _code(r) == 20051
    assert _call("patch", "/script/episodes/%s" % ep, {"locked": False})[0] == 200
    assert _call("post", "/script/episodes/%s/scenes" % ep, {"location": "解锁后"})[0] == 200
    del sid


def test_legacy_readonly():
    _mk_project("p_legacy", legacy=True)
    st, r = _call("get", "/projects/p_legacy/script/tree")
    assert st == 409 and _code(r) == 20052
    # 建集：即便不带 season_id，也必须先报 409（守卫先于参数校验）
    st, r = _call("post", "/projects/p_legacy/script/episodes", {})
    assert st == 409 and _code(r) == 20052
    assert _fresh_rows("SELECT 1 FROM script_seasons WHERE project_id='p_legacy'") == []


def test_not_found_codes():
    assert _code(_call("get", "/script/episodes/nope")[1]) == 40423
    assert _code(_call("patch", "/script/scenes/nope", {"location": "x"})[1]) == 40424
    assert _code(_call("patch", "/script/lines/nope", {"text": "x"})[1]) == 40425


def test_season_ownership_guard():
    _mk_project("p_a")
    _mk_project("p_b")
    sid_a = _call("get", "/projects/p_a/script/tree")[1]["data"][0]["season_id"]
    # 用 A 的 season 往 B 建集 → 拒绝
    st, r = _call("post", "/projects/p_b/script/episodes", {"season_id": sid_a, "count": 1})
    assert st == 400 and _code(r) == 10001
    # 缺 season_id → MISSING_FIELD
    st, r = _call("post", "/projects/p_b/script/episodes", {})
    assert st == 400
    # 重排同样校验归属
    st, r = _call("post", "/script/seasons/%s/reorder-episodes" % sid_a,
                  {"project_id": "p_b", "ordered_ids": []})
    assert st == 400 and _code(r) == 10001
