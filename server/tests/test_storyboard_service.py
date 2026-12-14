# -*- coding: utf-8 -*-
"""SPEC-DEV-003 T1：分镜服务层规则（建镜排号 / 锁定守卫 / 出场角色 / 批产 / 软删 / 枚举）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import script_service as svc
import storyboard_service as sb
from common import ApiError


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    conn.execute("INSERT INTO users (user_id, nickname) VALUES ('u_test', '测试')")
    conn.execute(
        "INSERT INTO projects (project_id, user_id, name, content_structure) VALUES ('p1','u_test','剧','v2')"
    )
    conn.commit()
    return conn


def _scene(conn, locked=False):
    eid = svc.get_tree(conn, "p1")[0]["episodes"][0]["episode_id"]
    if locked:
        svc.patch_episode(conn, eid, {"locked": True})
    return svc.create_scene(conn, eid, {"location": "柴房", "time_weather": "夜"})["scene_id"]


def test_create_shot_autonumber_and_defaults():
    conn = _conn()
    sid = _scene(conn)
    a = sb.create_shot(conn, sid, {"shot_size": "medium", "purpose": "逼问"})
    b = sb.create_shot(conn, sid, {"shot_size": "close"})
    assert a["index"] == 1 and b["index"] == 2
    assert a["duration_ms"] == 3000          # 默认时长
    assert a["qc_status"] == "pending"
    assert a["characters"] == []
    rows = sb.list_shots(conn, sid)
    assert [r["index"] for r in rows] == [1, 2]
    conn.close()


def test_enum_and_duration_guard():
    conn = _conn()
    sid = _scene(conn)
    with pytest.raises(ApiError) as e:
        sb.create_shot(conn, sid, {"shot_size": "ginormous"})
    assert e.value.code == 10001   # INVALID_PARAMS
    with pytest.raises(ApiError):
        sb.create_shot(conn, sid, {"camera_move": "teleport"})
    with pytest.raises(ApiError):
        sb.create_shot(conn, sid, {"duration_ms": 0})
    assert sb.list_shots(conn, sid) == []
    conn.close()


def test_locked_episode_blocks_all_writes():
    conn = _conn()
    sid = _scene(conn)
    shot = sb.create_shot(conn, sid, {"shot_size": "wide"})
    eid = svc.get_tree(conn, "p1")[0]["episodes"][0]["episode_id"]
    svc.patch_episode(conn, eid, {"locked": True})
    with pytest.raises(ApiError) as e:
        sb.create_shot(conn, sid, {"shot_size": "close"})
    assert e.value.code == 20051   # SCRIPT_LOCKED
    with pytest.raises(ApiError):
        sb.patch_shot(conn, shot["shot_id"], {"purpose": "改"})
    # 锁定也要能看
    assert len(sb.list_shots(conn, sid)) == 1
    conn.close()


def test_shot_lock_allows_only_unlock():
    conn = _conn()
    sid = _scene(conn)
    shot = sb.create_shot(conn, sid, {"shot_size": "ots"})
    sb.patch_shot(conn, shot["shot_id"], {"locked": True})
    with pytest.raises(ApiError) as e:
        sb.patch_shot(conn, shot["shot_id"], {"purpose": "偷偷改"})
    assert e.value.code == 20051   # SCRIPT_LOCKED
    unlocked = sb.patch_shot(conn, shot["shot_id"], {"locked": False})
    assert unlocked["locked"] == 0
    conn.close()


def test_characters_relation():
    conn = _conn()
    sid = _scene(conn)
    # 01 模块未提供 create_character（角色由资产提取/手动建），测试直接落一行
    conn.execute(
        "INSERT INTO script_characters (character_id, project_id, name) VALUES ('ch_yh','p1','云淮')"
    )
    conn.commit()
    c = {"character_id": "ch_yh"}
    shot = sb.create_shot(conn, sid, {
        "shot_size": "medium_close",
        "characters": [{"character_id": c["character_id"], "expression": "压抑", "pose": "站"}],
    })
    assert len(shot["characters"]) == 1
    assert shot["characters"][0]["character_name"] == "云淮"
    assert shot["characters"][0]["expression"] == "压抑"
    # 整体替换
    updated = sb.patch_shot(conn, shot["shot_id"], {"characters": []})
    assert updated["characters"] == []
    # 不存在的角色要拒绝
    with pytest.raises(ApiError):
        sb.patch_shot(conn, shot["shot_id"], {"characters": [{"character_id": "nope"}]})
    conn.close()


def test_batch_create_and_stats():
    conn = _conn()
    sid = _scene(conn)
    created = sb.batch_create(conn, sid, 4, {"shot_size": "wide", "duration_ms": 2500, "cost_est": 0.5})
    assert len(created) == 4
    assert [s["index"] for s in created] == [1, 2, 3, 4]
    st = sb.scene_stats(conn, sid)
    assert st["shot_count"] == 4
    assert st["total_ms"] == 10000
    assert st["cost_est"] == 2.0
    assert st["qc"]["pending"] == 4
    conn.close()


def test_drop_returns_snapshot_and_hides():
    conn = _conn()
    sid = _scene(conn)
    shot = sb.create_shot(conn, sid, {"shot_size": "close"})
    dropped = sb.drop_shot(conn, shot["shot_id"], "重拍")
    assert dropped["status"] == "dropped"
    assert dropped["note"] == "重拍"
    assert sb.list_shots(conn, sid) == []
    with pytest.raises(ApiError) as e:
        sb.patch_shot(conn, shot["shot_id"], {"purpose": "x"})
    assert e.value.code == 40427
    conn.close()


def test_reorder_requires_full_cover():
    conn = _conn()
    sid = _scene(conn)
    shots = sb.batch_create(conn, sid, 3, {"shot_size": "wide"})
    ids = [s["shot_id"] for s in shots]
    res = sb.reorder_shots(conn, sid, [ids[2], ids[0], ids[1]])
    assert res["ordered"] == [ids[2], ids[0], ids[1]]
    assert [r["index"] for r in sb.list_shots(conn, sid)] == [1, 2, 3]
    assert [r["shot_id"] for r in sb.list_shots(conn, sid)] == [ids[2], ids[0], ids[1]]
    with pytest.raises(ApiError):
        sb.reorder_shots(conn, sid, ids[:2])
    conn.close()


def test_missing_scene_404():
    conn = _conn()
    with pytest.raises(ApiError) as e:
        sb.list_shots(conn, "sc_nope")
    assert e.value.code == 40424
    conn.close()
