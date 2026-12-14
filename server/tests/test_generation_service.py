# -*- coding: utf-8 -*-
"""SPEC-DEV-004 T1：生成中心状态机（人工确认硬门槛 / 成本含失败 / 快照锁定 / 重试不自动排队）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import script_service as svc_script
import storyboard_service as svc_sb
import generation_service as gen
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
    shot = svc_sb.create_shot(conn, sc["scene_id"], {
        "duration_ms": 4000, "shot_size": "medium", "camera_move": "fixed", "camera_pos": "C1",
    })
    return conn, shot["shot_id"]


def test_prepare_is_readonly_and_has_worst_cost():
    conn, sid = _setup()
    before = conn.execute("SELECT COUNT(*) FROM shot_generation_tasks").fetchone()[0]
    plan = gen.prepare_batch(conn, "p1", [sid])
    after = conn.execute("SELECT COUNT(*) FROM shot_generation_tasks").fetchone()[0]
    assert before == after == 0            # 预览绝不写库
    assert plan["summary"]["shot_count"] == 1
    assert plan["summary"]["cost_worst"] > plan["summary"]["cost_est"]
    assert "不会产生任何模型调用" in plan["notice"]
    conn.close()


def test_confirm_is_hard_gate():
    conn, sid = _setup()
    t = gen.create_draft(conn, "p1", sid, {})
    assert t["status"] == "draft"

    # 未确认不能直接排队/运行（硬门槛）
    with pytest.raises(ApiError) as e:
        gen.transition(conn, t["task_id"], "queued")
    assert e.value.code == 20009   # INVALID_STATE

    t2 = gen.confirm_task(conn, t["task_id"], "tester")
    assert t2["status"] == "confirmed" and t2["confirmed_by"] == "tester"
    # 确认后也只到 confirmed，不能自动 running
    assert conn.execute("SELECT status FROM shot_generation_tasks").fetchone()[0] == "confirmed"

    t3 = gen.transition(conn, t["task_id"], "queued")
    assert t3["status"] == "queued"
    conn.close()


def test_failed_cost_counts_and_retry_needs_confirm():
    conn, sid = _setup()
    t = gen.create_draft(conn, "p1", sid, {})
    tid = t["task_id"]
    gen.confirm_task(conn, tid)
    gen.transition(conn, tid, "queued")
    gen.transition(conn, tid, "running")
    gen.transition(conn, tid, "qc")
    done = gen.transition(conn, tid, "done")

    # 用一条失败任务验证失败成本计入
    t2 = gen.create_draft(conn, "p1", sid, {})
    tid2 = t2["task_id"]
    gen.confirm_task(conn, tid2)
    gen.transition(conn, tid2, "queued")
    gen.transition(conn, tid2, "running")
    gen.record_cost(conn, tid2, 0.8, is_failed=True, note="超时")
    with pytest.raises(ApiError):
        gen.transition(conn, tid2, "failed")     # 失败必须写原因
    gen.transition(conn, tid2, "failed", "生成超时")
    failed = gen.get_task(conn, tid2)
    assert failed["cost_spent"] == 0.8

    retried = gen.retry_task(conn, tid2, "tester")
    assert retried["status"] == "confirmed" and retried["retry_count"] == 1
    assert gen.get_task(conn, tid2)["status"] == "confirmed"  # 重试后仍需人工确认

    st = gen.stats(conn, "p1")
    assert st["failed_cost"] == 0.8
    assert st["cost_spent"] >= 0.8
    conn.close()


def test_recipe_snapshot_locked():
    conn, sid = _setup()
    t = gen.create_draft(conn, "p1", sid, {"model_name": "m1"})
    snap = t["recipe_snapshot"]
    # 改镜头的机位不影响已建任务的快照
    svc_sb.patch_shot(conn, sid, {"camera_pos": "C2"})
    assert gen.get_task(conn, t["task_id"])["recipe_snapshot"] == snap
    conn.close()


def test_cross_project_shot_rejected():
    conn, sid = _setup()
    conn.execute("INSERT INTO projects (project_id,user_id,name,content_structure) VALUES ('p2','u','别的','v2')")
    conn.commit()
    with pytest.raises(ApiError):
        gen.prepare_batch(conn, "p2", [sid])
    conn.close()


def test_illegal_transition():
    conn, sid = _setup()
    t = gen.create_draft(conn, "p1", sid, {})
    tid = t["task_id"]
    with pytest.raises(ApiError):
        gen.transition(conn, tid, "done")
    gen.confirm_task(conn, tid)
    with pytest.raises(ApiError):
        gen.transition(conn, tid, "done")
    conn.close()
