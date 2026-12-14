# -*- coding: utf-8 -*-
"""SPEC-DEV-006 T2：导出中心（预览不建任务 / 占位诚实计数 / 丢失项落库 / 剪映草稿结构）。"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import script_service as svc_script
import storyboard_service as svc_sb
import audio_service as svc_audio
import export_service as svc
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
    eid = svc_script.get_tree(conn, "p1")[0]["episodes"][0]["episode_id"]
    sc = svc_script.create_scene(conn, eid, {"location": "柴房"})
    svc_script.create_line(conn, sc["scene_id"], {"text": "三年了，我回来了。"})
    svc_sb.create_shot(conn, sc["scene_id"], {
        "duration_ms": 3000, "shot_size": "medium", "camera_move": "fixed",
    })
    svc_sb.create_shot(conn, sc["scene_id"], {
        "duration_ms": 4000, "shot_size": "close", "camera_move": "pan",
    })
    return conn


def test_preview_reads_only_and_counts_placeholders():
    conn = _setup()
    before = conn.execute("SELECT COUNT(*) FROM export_jobs").fetchone()[0]
    pv = svc.preview(conn, "p1")
    after = conn.execute("SELECT COUNT(*) FROM export_jobs").fetchone()[0]
    assert before == after == 0        # 预览绝不建任务
    assert pv["shot_count"] == 2
    assert pv["ready_count"] == 0
    assert pv["placeholder_count"] == 2   # 没有 video_url，全是占位
    assert "占位片" in pv["notice"]
    conn.close()


def test_submission_rejected_when_placeholder():
    """投稿版不许带占位片——否则等于把占位当成品交付。"""
    conn = _setup()
    with pytest.raises(ApiError) as e:
        svc.create_job(conn, "p1", "submission")
    assert e.value.code == 10001
    assert "占位" in str(e.value.message)
    conn.close()


def test_placeholder_count_recorded_for_review():
    conn = _setup()
    job = svc.create_job(conn, "p1", "review")   # 审片小样允许占位
    assert job["placeholder_count"] == 2
    assert job["shot_count"] == 2
    conn.close()


def test_jianying_loss_items_persisted():
    conn = _setup()
    job = svc.create_job(conn, "p1", "jianying")
    got = svc.get_job(conn, job["job_id"])
    caps = {x["capability"] for x in got["loss_items"]}
    assert "转场" in caps and "调色" in caps and "画中画" in caps
    conn.close()


def test_no_shots_rejected():
    conn = _setup()
    conn.execute("DELETE FROM script_shots")
    conn.commit()
    with pytest.raises(ApiError) as e:
        svc.create_job(conn, "p1", "submission")
    assert e.value.code == 10002
    conn.close()


def test_invalid_purpose_rejected():
    conn = _setup()
    with pytest.raises(ApiError):
        svc.create_job(conn, "p1", "tiktok")
    conn.close()


def test_jianying_draft_structure(tmp_path, monkeypatch):
    conn = _setup()
    monkeypatch.setattr(svc, "OUT_DIR", str(tmp_path))
    job = svc.create_job(conn, "p1", "jianying")
    shots = svc._collect_shots(conn, "p1")
    subs = svc._collect_subtitles(conn, "p1")
    path = svc._export_jianying(conn, job["job_id"], job, shots, subs)
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as f:
        draft = json.load(f)
    assert draft["canvas_config"]["ratio"] == "16:9"
    assert len(draft["tracks"]) == 2
    assert len(draft["tracks"][0]["segments"]) == 2      # 两个镜
    assert draft["duration"] > 0
    assert draft["ai_generated"] is True
    conn.close()
