# -*- coding: utf-8 -*-
"""SPEC-DEV-001 T3：script_service 业务规则（CRUD/锁定/废弃/调序/改名联动/legacy 守卫）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import sqlite3

import pytest

import db as dbmod
import script_service as svc
from common import ApiError


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    conn.execute("INSERT INTO users (user_id, nickname) VALUES ('u_test', '测试用户')")
    conn.commit()
    return conn


def _project(conn, pid="p1", legacy=False):
    conn.execute(
        "INSERT INTO projects (project_id, user_id, name, content_structure) VALUES (?, 'u_test', ?, ?)",
        (pid, "项目" + pid, "legacy" if legacy else "v2"),
    )
    if legacy:
        conn.execute(
            'INSERT INTO segments (segment_id, project_id, "index", title) VALUES (?,?,1,?)',
            ("seg_" + pid, pid, "旧分场"),
        )
    conn.commit()
    return pid


def _error_code(exc: ApiError):
    return exc.code


# ---------------------------------------------------------------- 树与初始化

def test_tree_auto_creates_first_season_and_episode():
    conn = _conn()
    pid = _project(conn)
    tree = svc.get_tree(conn, pid)
    assert len(tree) == 1
    assert tree[0]["episodes"][0]["index"] == 1
    assert tree[0]["episodes"][0]["title"] == "第 1 集"
    conn.close()


def test_tree_rejects_legacy_project():
    conn = _conn()
    pid = _project(conn, "p_legacy", legacy=True)
    with pytest.raises(ApiError) as e:
        svc.get_tree(conn, pid)
    assert _error_code(e.value) == 20052   # SCRIPT_STRUCTURE_ONLY_V2
    conn.close()


def test_tree_rejects_unknown_project():
    conn = _conn()
    with pytest.raises(ApiError) as e:
        svc.get_tree(conn, "nope")
    assert _error_code(e.value) == 40404    # NOT_FOUND
    conn.close()


# ---------------------------------------------------------------- 集

def _season(conn, pid):
    return svc.get_tree(conn, pid)[0]["season_id"]


def test_create_episodes_increment_and_batch():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    made = svc.create_episodes(conn, pid, sid, count=3)
    assert [m["index"] for m in made] == [2, 3, 4]
    conn.close()


def test_patch_episode_updates_hooks():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    made = svc.create_episodes(conn, pid, sid)[0]
    ep = svc.patch_episode(conn, made["episode_id"], {
        "hook_open": "雨夜追杀", "hook_mid": "身份反转", "hook_end": "留下血书",
    })
    assert ep["hook_open"] == "雨夜追杀"
    assert ep["hook_end"] == "留下血书"
    conn.close()


def test_locked_episode_rejects_patch_and_allows_unlock():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    eid = svc.create_episodes(conn, pid, sid)[0]["episode_id"]
    svc.patch_episode(conn, eid, {"locked": True})
    with pytest.raises(ApiError) as e:
        svc.patch_episode(conn, eid, {"title": "改名"})
    assert _error_code(e.value) == 20051   # SCRIPT_LOCKED
    ep = svc.patch_episode(conn, eid, {"locked": 0})   # 唯一豁免：解锁
    assert ep["locked"] == 0
    conn.close()


def test_drop_episode_marks_not_deletes():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    eid = svc.create_episodes(conn, pid, sid)[0]["episode_id"]
    dropped = svc.drop_episode(conn, eid, "弃用")
    assert dropped["status"] == "dropped"
    n = conn.execute(
        "SELECT COUNT(*) FROM script_episodes WHERE episode_id=?", (eid,)
    ).fetchone()[0]
    assert n == 1   # 物理行保留
    with pytest.raises(ApiError) as e:
        svc.get_episode_detail(conn, eid)
    assert _error_code(e.value) == 40423   # SCRIPT_EPISODE_NOT_FOUND
    conn.close()


def test_reorder_locked_position_immutable():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    # 第 1 集由 ensure_first_season 自建，不能再 create（否则 DB 4 集、清单 3 个 → 覆盖校验先失败）
    a = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    b, c = [m["episode_id"] for m in svc.create_episodes(conn, pid, sid, count=2)]
    svc.patch_episode(conn, a, {"locked": True})
    # 把锁定集从位置 1 挪到位置 3 → 拒绝
    with pytest.raises(ApiError) as e:
        svc.reorder_episodes(conn, pid, sid, [b, c, a])
    assert _error_code(e.value) == 20054   # SCRIPT_REORDER_LOCKED
    # 锁定集保持原位的合法重排（2、3 互换，1 不动）
    res = svc.reorder_episodes(conn, pid, sid, [a, c, b])
    assert res["ordered"][0] == a
    conn.close()


def test_reorder_requires_full_coverage():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    a = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    with pytest.raises(ApiError) as e:
        svc.reorder_episodes(conn, pid, sid, [])
    assert _error_code(e.value) == 10001   # INVALID_PARAMS
    conn.close()


# ---------------------------------------------------------------- 场

def test_scene_crud_and_episode_lock_guard():
    conn = _conn()
    pid = _project(conn)
    sid = _season(conn, pid)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {
        "int_ext": "INT", "location": "玄天宗大殿", "time_weather": "日",
        "action": "大典抽骨", "beat": "冲突爆发",
    })
    assert sc["index"] == 1
    sc2 = svc.patch_scene(conn, sc["scene_id"], {"action": "大典抽骨·修订"})
    assert sc2["action"].endswith("修订")
    # 锁定集 → 禁止新增场 / 改场
    svc.patch_episode(conn, eid, {"locked": True})
    with pytest.raises(ApiError) as e:
        svc.create_scene(conn, eid, {})
    assert _error_code(e.value) == 20051
    with pytest.raises(ApiError) as e:
        svc.patch_scene(conn, sc["scene_id"], {"action": "x"})
    assert _error_code(e.value) == 20051
    svc.patch_episode(conn, eid, {"locked": 0})
    dropped = svc.drop_scene(conn, sc["scene_id"], "重写")
    assert dropped["status"] == "dropped"
    conn.close()


def test_scene_bad_int_ext_rejected():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    with pytest.raises(ApiError) as e:
        svc.create_scene(conn, eid, {"int_ext": "室内"})
    assert _error_code(e.value) == 10001
    conn.close()


# ---------------------------------------------------------------- 台词

def test_line_est_secs_and_crud():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {"location": "祭坛"})
    ln = svc.create_line(conn, sc["scene_id"], {
        "kind": "dialogue", "text": "你竟然敢背叛师门！",
        "emotion": "怒", "voice_id": "v_cold",
    })
    assert ln["est_secs"] is not None and ln["est_secs"] > 0
    ln2 = svc.patch_line(conn, ln["line_id"], {"text": "你竟然敢背叛师门！！", "emotion": "狂怒"})
    assert ln2["est_secs"] >= ln["est_secs"]
    dropped = svc.drop_line(conn, ln["line_id"], "删")
    assert dropped["status"] == "dropped"
    conn.close()


def test_line_requires_text():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {})
    with pytest.raises(ApiError) as e:
        svc.create_line(conn, sc["scene_id"], {"text": "   "})
    assert _error_code(e.value) == 10002   # MISSING_FIELD
    conn.close()


def test_line_rejects_unknown_character():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {})
    with pytest.raises(ApiError) as e:
        svc.create_line(conn, sc["scene_id"], {"text": "谁在说话", "character_id": "ghost"})
    assert _error_code(e.value) == 10001
    conn.close()


def test_line_rejects_bad_kind():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {})
    with pytest.raises(ApiError) as e:
        svc.create_line(conn, sc["scene_id"], {"text": "x", "kind": "singing"})
    assert _error_code(e.value) == 10001
    conn.close()


# ---------------------------------------------------------------- 角色

def test_character_stats_and_rename_syncs_events():
    conn = _conn()
    pid = _project(conn)
    cid = svc._uid("ch")
    conn.execute(
        "INSERT INTO script_characters (character_id, project_id, name) VALUES (?,?,?)",
        (cid, pid, "云澈"),
    )
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {"location": "大殿"})
    svc.create_line(conn, sc["scene_id"], {"text": "我不甘心！", "character_id": cid})
    svc.create_line(conn, sc["scene_id"], {"text": "旁白：天地变色", "kind": "narration"})
    # 事件表按名记录角色（JSON 数组）
    conn.execute(
        "INSERT INTO script_events (event_id, project_id, chapter_no, event_desc, characters)"
        " VALUES (?,?,1,'抽骨事件',?)",
        (svc._uid("ev"), pid, json.dumps(["云澈", "姬冰雪"], ensure_ascii=False)),
    )
    conn.commit()
    chars = svc.list_characters(conn, pid)
    me = [c for c in chars if c["character_id"] == cid][0]
    assert me["scene_count"] == 1 and me["line_count"] == 1
    # 改名 → 事件角色数组同步
    svc.patch_character(conn, pid, cid, {"name": "萧炎"})
    ev_names = json.loads(conn.execute(
        "SELECT characters FROM script_events WHERE project_id=?", (pid,)
    ).fetchone()[0])
    assert "萧炎" in ev_names and "云澈" not in ev_names
    # 台词走 character_id，无需联动，但读取名字正确
    n = conn.execute(
        "SELECT COUNT(*) FROM script_lines WHERE character_id=? AND status<>'dropped'", (cid,)
    ).fetchone()[0]
    assert n == 1
    conn.close()


def test_patch_character_rejects_empty_name():
    conn = _conn()
    pid = _project(conn)
    cid = svc._uid("ch")
    conn.execute(
        "INSERT INTO script_characters (character_id, project_id, name) VALUES (?,?,?)",
        (cid, pid, "甲"),
    )
    conn.commit()
    with pytest.raises(ApiError) as e:
        svc.patch_character(conn, pid, cid, {"name": "  "})
    assert _error_code(e.value) == 10001
    conn.close()


# ---------------------------------------------------------------- 详情

def test_episode_detail_counts():
    conn = _conn()
    pid = _project(conn)
    eid = svc.get_tree(conn, pid)[0]["episodes"][0]["episode_id"]
    sc = svc.create_scene(conn, eid, {"location": "A"})
    svc.create_line(conn, sc["scene_id"], {"text": "第一句"})
    svc.create_line(conn, sc["scene_id"], {"text": "第二句"})
    svc.create_line(conn, sc["scene_id"], {"text": "被删", })
    detail = svc.get_episode_detail(conn, eid)
    assert detail["scenes"][0]["line_count"] == 3
    assert detail["scenes"][0]["location"] == "A"
    conn.close()


def test_guard_rejects_legacy_write():
    conn = _conn()
    pid = _project(conn, "p_leg", legacy=True)
    with pytest.raises(ApiError) as e:
        svc.create_episodes(conn, pid, "any_season")
    assert _error_code(e.value) == 20052
    conn.close()
