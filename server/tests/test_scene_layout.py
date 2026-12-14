# -*- coding: utf-8 -*-
"""SPEC-DEV-002 C1/C3：场景布局 / 固定标记 / 机位（0..1 坐标 / 不可变约束 / 机位反查）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import scene_layout_service as svc
from common import ApiError


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(dbmod._SCHEMA)
    conn.executescript(dbmod._SCRIPT_SCHEMA)
    dbmod._migrate(conn)
    conn.execute("INSERT INTO users (user_id,nickname) VALUES ('u','t')")
    conn.execute("INSERT INTO projects (project_id,user_id,name,content_structure) VALUES ('p1','u','剧','v2')")
    conn.execute("INSERT INTO project_assets (asset_id,project_id,type,name) VALUES ('sc1','p1','scene','柴房')")
    conn.commit()
    return conn


def test_empty_layout_then_save():
    conn = _conn()
    lay = svc.get_layout(conn, "sc1")
    assert lay["layout_id"] is None and lay["marks"] == [] and lay["spots"] == []

    saved = svc.save_layout(conn, "sc1", {"width_m": 6.2, "height_m": 4.5})
    assert saved["layout_id"] and saved["width_m"] == 6.2
    # 幂等：再存一次不新建
    again = svc.save_layout(conn, "sc1", {"width_m": 6.5})
    assert again["layout_id"] == saved["layout_id"] and again["width_m"] == 6.5
    conn.close()


def test_marks_normalized_coords_and_immutable():
    conn = _conn()
    svc.save_layout(conn, "sc1", {})
    with pytest.raises(ApiError) as e:
        svc.add_mark(conn, "sc1", {"kind": "door", "name": "正门", "x": 1.5, "y": 0.5})
    assert e.value.code == 10001

    lay = svc.add_mark(conn, "sc1", {"kind": "door", "name": "正门", "x": 0.1, "y": 0.5, "immutable": 1})
    mark = [m for m in lay["marks"] if m["name"] == "正门"][0]
    assert (mark["x"], mark["y"]) == (0.1, 0.5)

    with pytest.raises(ApiError) as e2:
        svc.remove_mark(conn, mark["mark_id"])
    assert e2.value.code == 20058
    # 不可变元素仍能改位置（比如改场后门挪了）
    moved = svc.patch_mark(conn, mark["mark_id"], {"x": 0.2})
    assert [m for m in moved["marks"] if m["mark_id"] == mark["mark_id"]][0]["x"] == 0.2
    conn.close()


def test_camera_spots_and_resolve():
    conn = _conn()
    svc.save_layout(conn, "sc1", {})
    lay = svc.add_spot(conn, "sc1", {
        "name": "正门反打", "x": 0.15, "y": 0.8, "angle": 90,
        "shot_size": "medium", "note": "从门口往里拍",
    })
    spot = [s for s in lay["spots"] if s["name"] == "正门反打"][0]
    assert (spot["x"], spot["y"], spot["angle"]) == (0.15, 0.8, 90)

    # 03 导演台按名字反查（真实数据，不再按索引硬编码）
    found = svc.resolve_spot(conn, "sc1", "正门反打")
    assert found["spot_id"] == spot["spot_id"]
    assert svc.resolve_spot(conn, "sc1", "没这个机位") is None

    # 同名拒绝
    with pytest.raises(ApiError) as e:
        svc.add_spot(conn, "sc1", {"name": "正门反打", "x": 0.2, "y": 0.2})
    assert e.value.code == 10001

    svc.remove_spot(conn, spot["spot_id"])
    assert svc.resolve_spot(conn, "sc1", "正门反打") is None
    conn.close()


def test_wrong_asset_type_rejected():
    conn = _conn()
    conn.execute("INSERT INTO project_assets (asset_id,project_id,type,name) VALUES ('ch1','p1','role','云淮')")
    conn.commit()
    with pytest.raises(ApiError) as e:
        svc.get_layout(conn, "ch1")
    assert e.value.code == 10001
    conn.close()


def test_spot_xy_bounds_and_enum():
    conn = _conn()
    svc.save_layout(conn, "sc1", {})
    with pytest.raises(ApiError):
        svc.add_spot(conn, "sc1", {"name": "A", "x": -0.1, "y": 0.5})
    with pytest.raises(ApiError):
        svc.add_spot(conn, "sc1", {"name": "B", "x": 0.5, "y": 0.5, "shot_size": "ginormous"})
    conn.close()
