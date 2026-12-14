# -*- coding: utf-8 -*-
"""A2 人物小传：落真实列 / 不存在不预建垃圾行 / 锁定后禁止覆盖。"""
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
    cid = "ch_test_1"
    conn.execute(
        "INSERT INTO script_characters (character_id,project_id,name) VALUES (?,?,?)",
        (cid, "p1", "云淮"),
    )
    conn.commit()
    return conn, cid


def test_no_bio_until_written():
    conn, cid = _setup()
    assert svc.list_bios(conn, "p1") == []
    conn.close()


def test_upsert_creates_real_row():
    conn, cid = _setup()
    got = svc.upsert_bio(conn, "p1", cid, {
        "positioning": "落魄剑客", "life_story": "三年流亡",
        "motivation": "找回半块玉", "arc_start": "冷", "arc_turn": "认出", "arc_end": "归位",
    })
    assert got["positioning"] == "落魄剑客"
    row = conn.execute("SELECT * FROM script_bios WHERE character_id=?", (cid,)).fetchone()
    assert row is not None and row["arc_end"] == "归位"   # 真实列，非 JSON blob
    assert svc.list_bios(conn, "p1")[0]["character_name"] == "云淮"
    conn.close()


def test_lock_blocks_overwrite():
    conn, cid = _setup()
    svc.upsert_bio(conn, "p1", cid, {"positioning": "原", "status": "locked"})
    with pytest.raises(ApiError) as e:
        svc.upsert_bio(conn, "p1", cid, {"positioning": "改"})
    assert e.value.code == 40039
    assert conn.execute("SELECT positioning FROM script_bios WHERE character_id=?", (cid,)).fetchone()[0] == "原"
    conn.close()


def test_unlock_then_edit():
    conn, cid = _setup()
    svc.upsert_bio(conn, "p1", cid, {"positioning": "原", "status": "locked"})
    svc.upsert_bio(conn, "p1", cid, {"status": "confirmed"})
    got = svc.upsert_bio(conn, "p1", cid, {"positioning": "改"})
    assert got["positioning"] == "改"
    conn.close()


def test_unknown_character_rejected():
    conn, _ = _setup()
    with pytest.raises(ApiError) as e:
        svc.upsert_bio(conn, "p1", "ch_not_exist", {"positioning": "x"})
    assert e.value.code == 40038
    conn.close()
