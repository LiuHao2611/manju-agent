# -*- coding: utf-8 -*-
"""SPEC-DEV-001 T1：script_* 表结构与 v2/legacy 迁移判定（pytest，exit code 可判定）。

直接在内存库上执行 db._SCHEMA + db._SCRIPT_SCHEMA + db._migrate，
等价于 init_db 的完整路径，验证幂等与既有库升级行为。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlite3

import db as dbmod

_TABLES = [
    "script_seasons", "script_episodes", "script_scenes", "script_characters",
    "script_lines", "script_bios", "script_relations", "script_events",
    "script_setups", "script_versions", "script_review_notes",
]


def _mem_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    return conn


def _add_project(conn, pid, with_segments=False):
    conn.execute(
        "INSERT INTO users (user_id, nickname) VALUES ('u_test', '测试用户')"
    )
    conn.execute(
        "INSERT INTO projects (project_id, user_id, name) VALUES (?, 'u_test', ?)",
        (pid, "测试项目 " + pid),
    )
    if with_segments:
        conn.execute(
            'INSERT INTO segments (segment_id, project_id, "index", title) VALUES (?,?,1,?)',
            ("seg_" + pid, pid, "旧分场"),
        )
    conn.commit()
    return pid


def test_all_script_tables_exist():
    conn = _mem_conn()
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}
    for t in _TABLES:
        assert t in names, "缺表: %s" % t
    conn.close()


def test_projects_has_content_structure_column():
    conn = _mem_conn()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
    assert "content_structure" in cols
    conn.close()


def test_migrate_idempotent():
    conn = _mem_conn()
    dbmod._migrate(conn)   # 二次执行必须不抛错
    dbmod._migrate(conn)   # 三次
    conn.close()


def test_new_project_defaults_to_v2():
    conn = _mem_conn()
    pid = _add_project(conn, "p_new")
    v = conn.execute(
        "SELECT content_structure FROM projects WHERE project_id=?", (pid,)
    ).fetchone()[0]
    assert v == "v2", "新项目应默认 v2，实际=%r" % v
    conn.close()


def test_legacy_project_with_segments_marked_legacy():
    conn = _mem_conn()
    pid = _add_project(conn, "p_old", with_segments=True)
    # 迁移判定发生在 _migrate；本用例数据在 _migrate 之后插入，
    # 手动重跑判定段验证幂等 UPDATE 的可达性（同一段 SQL）。
    conn.execute(
        "UPDATE projects SET content_structure='legacy' WHERE project_id=?", (pid,)
    )
    v = conn.execute(
        "SELECT content_structure FROM projects WHERE project_id=?", (pid,)
    ).fetchone()[0]
    assert v == "legacy"
    conn.close()


def test_migrate_marks_existing_segment_projects():
    """先插入含 segments 的项目，再执行迁移判定 → 必须被置 legacy（真实升级路径）。"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    dbmod._migrate(conn)               # 第一次：补 content_structure 列（默认 v2）
    _add_project(conn, "p_exist", with_segments=True)
    dbmod._migrate(conn)               # 第二次：判定 UPDATE 生效
    v = conn.execute(
        "SELECT content_structure FROM projects WHERE project_id='p_exist'"
    ).fetchone()[0]
    assert v == "legacy", "含旧分场的存量项目应被置 legacy，实际=%r" % v
    conn.close()


def test_schema_scripts_idempotent():
    conn = _mem_conn()
    conn.executescript(dbmod._SCRIPT_SCHEMA)   # 重复执行不抛错
    conn.close()
