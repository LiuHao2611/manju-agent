# -*- coding: utf-8 -*-
"""A5 章节事件表：真实列 / 原文定位 / 改编状态 / 涉及角色。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import script_service as svc
from common import ApiError


def _setup():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    conn.execute("INSERT INTO users (user_id,nickname) VALUES ('u','t')")
    conn.execute("INSERT INTO projects (project_id,user_id,name,content_structure) VALUES ('p1','u','剧','v2')")
    conn.commit()
    return conn


def test_create_event_with_source_ref():
    conn = _setup()
    e = svc.create_event(conn, "p1", {
        "chapter_no": 3, "chapter_ref": "第三章·雨夜",
        "event_desc": "云淮跪在柴房外", "consequence": "沈砚认出半块玉",
        "characters": ["云淮", "沈砚"], "emotion": "压抑", "est_secs": 18,
    })
    assert e["chapter_ref"] == "第三章·雨夜"
    assert e["characters"] == ["云淮", "沈砚"]
    row = conn.execute("SELECT * FROM script_events WHERE event_id=?", (e["event_id"],)).fetchone()
    assert row is not None and row["est_secs"] == 18   # 真实列
    conn.close()


def test_adapt_status_transition():
    conn = _setup()
    e = svc.create_event(conn, "p1", {"event_desc": "事件"})
    assert e["adapt_status"] == "unadapted"
    svc.patch_event(conn, "p1", e["event_id"], {"adapt_status": "adapted"})
    got = conn.execute("SELECT adapt_status FROM script_events WHERE event_id=?", (e["event_id"],)).fetchone()[0]
    assert got == "adapted"
    with pytest.raises(ApiError):
        svc.patch_event(conn, "p1", e["event_id"], {"adapt_status": "bad"})
    conn.close()


def test_drop_hides_event():
    conn = _setup()
    e = svc.create_event(conn, "p1", {"event_desc": "事件"})
    svc.patch_event(conn, "p1", e["event_id"], {"adapt_status": "dropped"})
    assert svc.list_events(conn, "p1") == []
    conn.close()


def test_empty_desc_rejected():
    conn = _setup()
    with pytest.raises(ApiError):
        svc.create_event(conn, "p1", {"event_desc": "  "})
    conn.close()
