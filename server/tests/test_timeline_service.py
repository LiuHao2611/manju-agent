# -*- coding: utf-8 -*-
"""SPEC-DEV-006 T1：时间线聚合与导出检查（时间轴连续 / 台词不跨场 / 锚点对齐 / 阻塞项）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as dbmod
import script_service as svc
import storyboard_service as sb
import timeline_service as tl


def _setup():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    conn.execute("INSERT INTO users (user_id, nickname) VALUES ('u','t')")
    conn.execute("INSERT INTO projects (project_id,user_id,name,content_structure) VALUES ('p1','u','剧','v2')")
    conn.commit()
    eid = svc.get_tree(conn, "p1")[0]["episodes"][0]["episode_id"]
    return conn, eid


def test_empty_episode_is_exportable_false():
    conn, eid = _setup()
    data = tl.build_timeline(conn, eid)
    assert data["tracks"]["v1"] == []
    assert data["duration_ms"] == 1          # 兜底，不返回 0（前端除法会崩）
    chk = tl.export_check(conn, eid)
    assert chk["can_export"] is False
    assert any(i["code"] == "has-shots" and not i["ok"] for i in chk["items"])
    conn.close()


def test_v1_timeline_is_contiguous():
    conn, eid = _setup()
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    ids = [s["shot_id"] for s in sb.batch_create(conn, sc["scene_id"], 3, {"duration_ms": 2000})]
    data = tl.build_timeline(conn, eid)
    v1 = data["tracks"]["v1"]
    assert len(v1) == 3
    assert [c["start_ms"] for c in v1] == [0, 2000, 4000]
    assert data["duration_ms"] == 6000
    assert [c["shot_id"] for c in v1] == ids
    conn.close()


def test_lines_spread_inside_scene_and_never_cross():
    conn, eid = _setup()
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    sb.batch_create(conn, sc["scene_id"], 2, {"duration_ms": 3000})   # 场长 6s
    # 三句共 9s，超过场长 → 必须截断在场尾内
    for text in ("一句", "二句", "三句"):
        svc.create_line(conn, sc["scene_id"], {"text": text})
    data = tl.build_timeline(conn, eid)
    subs = data["tracks"]["s"]
    assert len(subs) == 3
    assert subs[0]["start_ms"] == 0
    for s in subs:
        assert s["start_ms"] + s["dur_ms"] <= data["duration_ms"] + 1, "字幕不得跨出本集"
    conn.close()


def test_line_anchored_to_shot_that_references_it():
    conn, eid = _setup()
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    shot = sb.create_shot(conn, sc["scene_id"], {"duration_ms": 4000})
    # est_secs 由后端按字数估，不接受外部指定（避免手填与实际朗读不一致）
    ln = svc.create_line(conn, sc["scene_id"], {"text": "锚点台词"})
    expect_ms = int(round(ln["est_secs"] * 1000))
    # 第二镜引用这句台词；镜 1 占 0-4000，故台词应从 4000 起
    sb.create_shot(conn, sc["scene_id"], {"duration_ms": 3000, "line_id": ln["line_id"]})
    data = tl.build_timeline(conn, eid)
    sub = [s for s in data["tracks"]["s"] if s["line_id"] == ln["line_id"]][0]
    assert sub["start_ms"] == 4000
    assert sub["dur_ms"] == expect_ms
    del shot
    conn.close()


def test_narration_goes_to_subtitles_but_not_dialogue_track():
    conn, eid = _setup()
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    sb.create_shot(conn, sc["scene_id"], {"duration_ms": 2000})
    svc.create_line(conn, sc["scene_id"], {"text": "旁白一句", "kind": "narration"})
    conn.execute("INSERT INTO script_characters (character_id,project_id,name) VALUES ('ch1','p1','云淮')")
    conn.commit()
    svc.create_line(conn, sc["scene_id"], {"text": "云淮说话", "character_id": "ch1", "kind": "dialogue"})
    data = tl.build_timeline(conn, eid)
    assert len(data["tracks"]["s"]) == 2
    assert len(data["tracks"]["a1"]) == 1        # 只有有角色的那句进对白轨
    assert data["tracks"]["a1"][0]["character_name"] == "云淮"
    conn.close()


def test_scene_groups_and_stats():
    conn, eid = _setup()
    s1 = svc.create_scene(conn, eid, {"location": "柴房"})
    s2 = svc.create_scene(conn, eid, {"location": "大堂"})
    sb.batch_create(conn, s1["scene_id"], 2, {"duration_ms": 2500, "cost_est": 0.5})
    sb.batch_create(conn, s2["scene_id"], 1, {"duration_ms": 4000})
    data = tl.build_timeline(conn, eid)
    assert [g["index"] for g in data["scenes"]] == [1, 2]
    assert data["scenes"][0]["start_ms"] == 0 and data["scenes"][0]["end_ms"] == 5000
    assert data["scenes"][1]["start_ms"] == 5000
    st = data["stats"]
    assert st["shot_count"] == 3 and st["line_count"] == 0
    assert st["estimated_secs"] == 9.0
    assert st["cost_est"] == 1.0
    conn.close()


def test_export_check_blocks_on_qc_and_pending():
    conn, eid = _setup()
    sc = svc.create_scene(conn, eid, {"location": "柴房"})
    s = sb.create_shot(conn, sc["scene_id"], {"duration_ms": 3000})
    chk = tl.export_check(conn, eid)
    assert chk["can_export"] is False
    codes = {i["code"]: i["ok"] for i in chk["items"]}
    assert codes["shots-ready"] is False        # 草稿状态
    assert codes["music-license"] is False      # 05 未接线，如实标缺口
    sb.patch_shot(conn, s["shot_id"], {"status": "done", "qc_status": "pass"})
    chk2 = tl.export_check(conn, eid)
    assert {i["code"]: i["ok"] for i in chk2["items"]}["qc-pass"] is True
    conn.close()
