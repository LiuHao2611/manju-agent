# -*- coding: utf-8 -*-
"""创意工坊·会话搜索（M5）+ 会话笔记置顶（V6）后端验收。

依据 docs/灵感创作模块_详细设计手册.md 与开发手册：
- M5 会话库搜索：标题 LIKE 命中正确；不相关词返回空。
- V6 笔记置顶（pinned）：新增可置顶；pinned_only=1 过滤；置顶状态可改。

用独立临时库 + TestClient（不碰真实库、不依赖在线 LLM）。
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


def _create(title):
    r = client.post(P + "/session/create", json={"title": title, "mode": "主题"})
    assert r.status_code == 200, r.text
    return r.json()["data"]["session"]["session_id"]


# ---------------------------------------------------------------------- M5
def test_m5_search_matches_title_and_excludes_unrelated():
    """M5：搜索词命中标题的会话应返回，不相关的不返回。"""
    sid_a = _create("赛博朋克雨夜霓虹街头")
    sid_b = _create("古风庭院落雪寻梅")

    r = client.get(P + "/sessions/search", params={"q": "赛博"})
    assert r.status_code == 200, r.text
    items = r.json()["data"]["items"]
    got_ids = {it["session_id"] for it in items}
    assert sid_a in got_ids, "应命中标题含「赛博」的会话"
    assert sid_b not in got_ids, "不应返回标题无关的会话"

    # 不相关词 → 空结果（不报错）
    r2 = client.get(P + "/sessions/search", params={"q": "zzz不存在的词zzz"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["items"] == [], "不相关词应返回空列表"


def test_m5_search_requires_query():
    """M5：缺搜索词必须 4xx（非 500）。"""
    r = client.get(P + "/sessions/search", params={"q": "   "})
    assert r.status_code == 400, r.text


# ---------------------------------------------------------------------- V6
def test_v6_note_pin_filter_and_toggle():
    """V6：笔记可置顶；pinned_only=1 只返回置顶；置顶状态可改。"""
    sid = _create("笔记置顶测试会话")

    # 新增两条：一条置顶、一条不置顶
    rp = client.post(P + "/session/%s/notes" % sid,
                     json={"content": "常驻：主角左眼有疤", "pinned": True})
    assert rp.status_code == 200, rp.text
    pinned_id = rp.json()["data"]["note_id"]

    ru = client.post(P + "/session/%s/notes" % sid,
                     json={"content": "临时：第一轮草图", "pinned": False})
    assert ru.status_code == 200, ru.text
    unpinned_id = ru.json()["data"]["note_id"]

    # 全部：2 条
    all_r = client.get(P + "/session/%s/notes" % sid)
    assert all_r.status_code == 200, all_r.text
    assert len(all_r.json()["data"]["items"]) == 2, "应返回全部 2 条笔记"

    # 仅置顶：1 条且内容为常驻
    pin_r = client.get(P + "/session/%s/notes" % sid, params={"pinned_only": 1})
    assert pin_r.status_code == 200, pin_r.text
    pin_items = pin_r.json()["data"]["items"]
    assert len(pin_items) == 1, "pinned_only=1 应只返回 1 条置顶笔记"
    assert pin_items[0]["note_id"] == pinned_id

    # 把未置顶那条改为置顶
    up = client.put(P + "/session/%s/notes/%s" % (sid, unpinned_id),
                    json={"pinned": True})
    assert up.status_code == 200, up.text
    pin_r2 = client.get(P + "/session/%s/notes" % sid, params={"pinned_only": 1})
    assert len(pin_r2.json()["data"]["items"]) == 2, "改置顶后 pinned_only=1 应返回 2 条"
