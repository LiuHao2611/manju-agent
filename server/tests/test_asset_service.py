# -*- coding: utf-8 -*-
"""SPEC-DEV-002 T1：资产/造型/参考图（自动造型 / 默认排他 / 完成度 / 重名 / 归档）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import asset_service as svc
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
    conn.commit()
    return conn


def test_role_gets_default_look():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role", "role_type": "protagonist"})
    assert a["look_count"] == 1
    assert a["looks"][0]["name"] == "常服"
    assert a["looks"][0]["is_default"] == 1
    conn.close()


def test_default_look_is_exclusive():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    l2 = svc.create_look(conn, a["asset_id"], {"name": "夜行衣", "is_default": 1})
    assert l2["is_default"] == 1
    detail = svc.get_asset(conn, a["asset_id"])
    defaults = [l for l in detail["looks"] if l["is_default"] == 1]
    assert len(defaults) == 1 and defaults[0]["name"] == "夜行衣"
    conn.close()


def test_duplicate_look_name_rejected():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    with pytest.raises(ApiError) as e:
        svc.create_look(conn, a["asset_id"], {"name": "常服"})
    assert e.value.code == 10001
    conn.close()


def test_ref_progress_and_replace():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    lid = a["looks"][0]["look_id"]
    assert a["progress"]["have"] == 0 and len(a["progress"]["missing"]) == 6

    for k in ("base", "still", "front", "side"):
        svc.add_ref(conn, lid, k, "/img/%s.png" % k)
    d = svc.get_asset(conn, a["asset_id"])
    assert d["progress"]["have"] == 4
    assert set(d["progress"]["missing"]) == {"back", "turnaround"}

    # 同图类重复登记 = 替换，不新增
    svc.add_ref(conn, lid, "base", "/img/base2.png")
    d2 = svc.get_asset(conn, a["asset_id"])
    base = [r for r in d2["looks"][0]["refs"] if r["kind"] == "base"]
    assert len(base) == 1 and base[0]["file_path"] == "/img/base2.png"
    conn.close()


def test_bad_type_and_missing_name():
    conn = _conn()
    with pytest.raises(ApiError):
        svc.create_asset(conn, "p1", {"name": "x", "type": "monster"})
    with pytest.raises(ApiError) as e:
        svc.create_asset(conn, "p1", {"name": "  "})
    assert e.value.code == 10002
    with pytest.raises(ApiError):
        svc.create_asset(conn, "p1", {"name": "x", "rating": "Z"})
    conn.close()


def test_binding_to_script_character_and_archive():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    conn.execute(
        "INSERT INTO script_characters (character_id,project_id,name,asset_id) VALUES ('ch1','p1','云淮',?)",
        (a["asset_id"],),
    )
    conn.commit()
    d = svc.get_asset(conn, a["asset_id"])
    assert [c["name"] for c in d["bound_characters"]] == ["云淮"]

    svc.patch_asset(conn, a["asset_id"], {"status": "archived"})
    assert svc.list_assets(conn, "p1") == []     # 归档后不出现在列表
    assert svc.get_asset(conn, a["asset_id"])["status"] == "archived"  # 但仍可直读
    conn.close()


# ---------------------------------------------------------------- B2/B3/B4

@pytest.mark.parametrize("kind", ["expressions", "poses", "signatures"])
def test_sub_crud_and_detail_includes(kind):
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    aid = a["asset_id"]
    payload = {
        "expressions": {"name": "压抑", "intensity": "中"},
        "poses": {"name": "倚门", "rig_preset": "idle", "fit_close": 0},
        "signatures": {"name": "左眉断口", "location": "左眉尾", "required": 1},
    }[kind]

    item = svc.add_sub(conn, aid, kind, payload)
    assert item["name"] == payload["name"]

    detail = svc.get_asset(conn, aid)
    assert len(detail[kind]) == 1
    assert detail[kind][0]["name"] == payload["name"]

    # 改
    updated = svc.patch_sub(conn, item[svc._SUB_ENTITIES[kind]["id"]], kind, {"note": "改过的"})
    assert updated["note"] == "改过的"
    # 删
    svc.remove_sub(conn, item[svc._SUB_ENTITIES[kind]["id"]], kind)
    assert svc.list_sub(conn, aid, kind) == []
    conn.close()


def test_sub_validations():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    aid = a["asset_id"]

    with pytest.raises(ApiError) as e:
        svc.add_sub(conn, aid, "expressions", {"name": "  "})
    assert e.value.code == 10002

    svc.add_sub(conn, aid, "expressions", {"name": "压抑"})
    with pytest.raises(ApiError) as e2:
        svc.add_sub(conn, aid, "expressions", {"name": "压抑"})
    assert e2.value.code == 10001

    # 姿态必须有骨骼预设或参考图
    with pytest.raises(ApiError) as e3:
        svc.add_sub(conn, aid, "poses", {"name": "倚门"})
    assert e3.value.code == 10002

    with pytest.raises(ApiError) as e4:
        svc.patch_sub(conn, "not_exist", "poses", {"name": "x"})
    assert e4.value.code == 40429
    conn.close()


def test_pose_fit_flags_are_real_columns():
    conn = _conn()
    a = svc.create_asset(conn, "p1", {"name": "云淮", "type": "role"})
    p = svc.add_sub(conn, a["asset_id"], "poses", {
        "name": "特写侧身", "ref_path": "/x.png",
        "fit_wide": 0, "fit_medium": 0, "fit_close": 1,
    })
    assert (p["fit_wide"], p["fit_medium"], p["fit_close"]) == (0, 0, 1)
    # 确认落在真实列而非 JSON blob
    row = conn.execute("SELECT fit_wide, fit_medium, fit_close FROM role_poses WHERE pose_id=?",
                       (p["pose_id"],)).fetchone()
    assert tuple(row) == (0, 0, 1)
    conn.close()
