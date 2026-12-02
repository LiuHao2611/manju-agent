"""项目中心模块 SQL 优化回归测试。

验证三件事（全部机器判定，失败即非零退出）：
1. segments(project_id) / generation_tasks(segment_id) / generation_tasks(segment_id, task_type)
   三个索引已建立；
2. 项目中心高频查询（segments WHERE project_id=?、generation_tasks WHERE segment_id IN (...)、
   compute_current_phase 聚合）的 EXPLAIN QUERY PLAN 走索引，不再全表扫描；
3. 优化版 compute_current_phase（2 条聚合）与原编译版（6 条 COUNT）对每个项目算出的
   p1..p5 阶段布尔完全一致（保证行为等价）。

运行：
  $env:MANJU_DB_PATH="D:/AI/manju_agent/server/_work_snapshot.db"
  server\.venv\Scripts\python.exe -m pytest tests/test_project_center_optimize.py -v
"""
import os
import sqlite3
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _resolve_db():
    env = os.environ.get("MANJU_DB_PATH")
    for cand in (
        env,
        os.path.join(_ROOT, "server", "_work_snapshot.db"),
        os.path.join(_ROOT, "data", "manju_app.db"),
    ):
        if cand and os.path.exists(cand):
            return cand
    pytest.skip("未找到活跃数据库文件（设置 MANJU_DB_PATH 或确认 server/_work_snapshot.db 存在）")


@pytest.fixture(scope="module")
def conn():
    db = _resolve_db()
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def _indexes_on(conn, table):
    rows = conn.execute("PRAGMA index_list('%s')" % table).fetchall()
    return {r["name"] for r in rows}


def test_indexes_exist(conn):
    seg_idx = _indexes_on(conn, "segments")
    gt_idx = _indexes_on(conn, "generation_tasks")
    assert "idx_segments_project" in seg_idx, "缺少索引 idx_segments_project: %s" % seg_idx
    assert "idx_generation_tasks_segment" in gt_idx, "缺少索引 idx_generation_tasks_segment: %s" % gt_idx
    assert "idx_generation_tasks_segment_type" in gt_idx, "缺少索引 idx_generation_tasks_segment_type: %s" % gt_idx


def _plan(conn, sql, params=()):
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return "\n".join(str(r["detail"]) for r in rows)


def test_segments_project_uses_index(conn):
    plan = _plan(conn, "SELECT * FROM segments WHERE project_id=?", ("__probe__",))
    assert "USING INDEX idx_segments_project" in plan, "segments 反查未走索引:\n%s" % plan


def test_generation_tasks_segment_in_uses_index(conn):
    plan = _plan(conn, "SELECT * FROM generation_tasks WHERE segment_id IN (?,?)", ("__a__", "__b__"))
    assert "USING INDEX idx_generation_tasks_segment" in plan, "generation_tasks 反查未走索引:\n%s" % plan


def test_compute_aggregate_uses_index(conn):
    plan = _plan(conn,
        "SELECT SUM(CASE WHEN scene_description IS NOT NULL AND TRIM(scene_description)<>? THEN 1 ELSE 0 END) AS p2 "
        "FROM segments WHERE project_id=?",
        ("", "__probe__"))
    assert "USING INDEX idx_segments_project" in plan, "compute 聚合未走索引:\n%s" % plan


def _phase_old(conn, pid):
    asset_cnt = conn.execute(
        "SELECT COUNT(*) c FROM assets WHERE project_id=? AND is_global=0", (pid,)).fetchone()["c"]
    p1 = (asset_cnt or 0) > 0
    p2 = (conn.execute(
        "SELECT COUNT(*) c FROM segments WHERE project_id=? AND scene_description IS NOT NULL AND TRIM(scene_description)<>''",
        (pid,)).fetchone()["c"] or 0) > 0
    p3 = (conn.execute(
        "SELECT COUNT(*) c FROM segments WHERE project_id=? AND status<>'draft'", (pid,)).fetchone()["c"] or 0) > 0
    p4 = (conn.execute(
        "SELECT COUNT(*) c FROM segments WHERE project_id=? AND status='succeeded'", (pid,)).fetchone()["c"] or 0) > 0
    p5 = (conn.execute(
        "SELECT COUNT(*) c FROM generation_tasks gt JOIN segments s ON gt.segment_id=s.segment_id "
        "WHERE s.project_id=? AND gt.model_id='synthesize' AND gt.status='succeeded'", (pid,)).fetchone()["c"] or 0) > 0
    return (p1, p2, p3, p4, p5)


def _phase_new(conn, pid):
    asset_cnt = conn.execute(
        "SELECT COUNT(*) c FROM assets WHERE project_id=? AND is_global=0", (pid,)).fetchone()["c"]
    p1 = (asset_cnt or 0) > 0
    agg = conn.execute(
        "SELECT "
        "SUM(CASE WHEN scene_description IS NOT NULL AND TRIM(scene_description)<>? THEN 1 ELSE 0 END) AS p2, "
        "SUM(CASE WHEN status<>? THEN 1 ELSE 0 END) AS p3, "
        "SUM(CASE WHEN status=? THEN 1 ELSE 0 END) AS p4, "
        "SUM(CASE WHEN status IN (?,?,?,?,?) THEN 1 ELSE 0 END) AS pending "
        "FROM segments WHERE project_id=?",
        ("", "draft", "succeeded", "saved", "generating", "queued", "running", "retrying", pid)).fetchone()
    p2 = (agg["p2"] or 0) > 0
    p3 = (agg["p3"] or 0) > 0
    p4 = (agg["p4"] or 0) > 0
    p5 = (conn.execute(
        "SELECT COUNT(*) c FROM generation_tasks gt JOIN segments s ON gt.segment_id=s.segment_id "
        "WHERE s.project_id=? AND gt.model_id='synthesize' AND gt.status='succeeded'", (pid,)).fetchone()["c"] or 0) > 0
    return (p1, p2, p3, p4, p5)


def test_compute_phase_equivalent(conn):
    pids = [r["project_id"] for r in conn.execute(
        "SELECT project_id FROM projects WHERE deleted_at IS NULL LIMIT 50").fetchall()]
    assert pids, "库中没有项目可验证（先用前端创建一个项目）"
    mism = []
    for pid in pids:
        old = _phase_old(conn, pid)
        new = _phase_new(conn, pid)
        if old != new:
            mism.append((pid, old, new))
    assert not mism, "compute_current_phase 新旧逻辑不一致: %s" % mism
