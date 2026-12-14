# -*- coding: utf-8 -*-
"""A3 人物关系图谱：真实列 CRUD / 六种关系 / 点击节点列出相关场次。"""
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
    for i, name in enumerate(("云淮", "沈砚"), 1):
        conn.execute("INSERT INTO script_characters (character_id,project_id,name) VALUES (?,?,?)",
                     ("ch%d" % i, "p1", name))
    conn.commit()
    return conn


def test_create_and_list_real_columns():
    conn = _setup()
    r = svc.create_relation(conn, "p1", {
        "from_char": "ch1", "to_char": "ch2", "rel_type": "enemy",
        "visibility": "secret", "note": "半块玉之仇",
    })
    assert r["rel_type"] == "enemy" and r["visibility"] == "secret"
    row = conn.execute("SELECT * FROM script_relations WHERE relation_id=?", (r["relation_id"],)).fetchone()
    assert row is not None and row["note"] == "半块玉之仇"   # 真实列
    listed = svc.list_relations(conn, "p1")
    assert listed[0]["from_name"] == "云淮" and listed[0]["to_name"] == "沈砚"
    conn.close()


def test_all_six_types():
    conn = _setup()
    for t in ("kin", "mentor", "enemy", "love", "interest", "secret"):
        svc.create_relation(conn, "p1", {"from_char": "ch1", "to_char": "ch2", "rel_type": t})
    assert len(svc.list_relations(conn, "p1")) == 6
    conn.close()


def test_reject_invalid_type_and_self():
    conn = _setup()
    with pytest.raises(ApiError):
        svc.create_relation(conn, "p1", {"from_char": "ch1", "to_char": "ch2", "rel_type": "unknown"})
    with pytest.raises(ApiError):
        svc.create_relation(conn, "p1", {"from_char": "ch1", "to_char": "ch1", "rel_type": "kin"})
    conn.close()


def test_patch_and_drop():
    conn = _setup()
    r = svc.create_relation(conn, "p1", {"from_char": "ch1", "to_char": "ch2", "rel_type": "enemy"})
    svc.patch_relation(conn, "p1", r["relation_id"], {"rel_type": "interest", "status": "ended"})
    got = conn.execute("SELECT * FROM script_relations WHERE relation_id=?", (r["relation_id"],)).fetchone()
    assert got["rel_type"] == "interest" and got["status"] == "ended"
    svc.patch_relation(conn, "p1", r["relation_id"], {"status": "dropped"})
    assert svc.list_relations(conn, "p1") == []
    conn.close()


def test_character_scenes():
    conn = _setup()
    sid = svc.ensure_first_season(conn, "p1")
    eid = conn.execute('SELECT episode_id FROM script_episodes WHERE season_id=? ORDER BY "index"', (sid,)).fetchone()[0]
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    svc.create_line(conn, sc["scene_id"], {"text": "三年了。", "character_id": "ch1"})
    scenes = svc.character_scenes(conn, "p1", "ch1")
    assert len(scenes) == 1 and scenes[0]["scene_id"] == sc["scene_id"]
    assert svc.character_scenes(conn, "p1", "ch2") == []
    conn.close()
