# -*- coding: utf-8 -*-
"""SPEC-DEV-005 T1：配音表红线（手动同步 / 台词改动不自动重配 / 音轨唯一采用 / 授权）。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import db as dbmod
import script_service as svc_script
import audio_service as svc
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
    ln = svc_script.create_line(conn, sc["scene_id"], {"text": "三年了，我回来了。"})
    return conn, sc["scene_id"], ln["line_id"]


def test_manual_sync_is_idempotent():
    conn, sid, lid = _setup()
    r1 = svc.sync_dubs(conn, "p1")
    assert r1["added"] == 1
    r2 = svc.sync_dubs(conn, "p1")
    assert r2["added"] == 0           # 不重复建
    assert len(svc.list_dubs(conn, "p1")) == 1
    conn.close()


def test_line_edit_never_auto_revoice():
    """红线：台词改了不触发自动重配；只有用户手动 sync 才刷新时长快照。"""
    conn, sid, lid = _setup()
    svc.sync_dubs(conn, "p1")
    d = svc.list_dubs(conn, "p1")[0]
    v = svc.create_voice(conn, "p1", {"name": "青年男·冷", "kind": "preset"})
    svc.patch_dub(conn, d["dub_id"], {"voice_id": v["voice_id"], "emotion": "压抑"})
    svc.add_track(conn, d["dub_id"], {"file_path": "/a.wav", "duration_ms": 2400})
    svc.adopt_track(conn, svc.list_dubs(conn, "p1")[0]["adopted_track"]["track_id"])
    svc.mark_voiced(conn, d["dub_id"])
    svc.confirm_dub(conn, d["dub_id"])
    assert svc.list_dubs(conn, "p1")[0]["status"] == "confirmed"

    # 改台词正文（模拟用户回剧本改字）
    svc_script.patch_line(conn, lid, {"text": "三年了，我回来了！"})
    # 配音条目仍是 confirmed，没有被自动退回 needs_revoice
    assert svc.list_dubs(conn, "p1")[0]["status"] == "confirmed"
    # 手动 sync 也不碰已确认条目
    svc.sync_dubs(conn, "p1")
    assert svc.list_dubs(conn, "p1")[0]["status"] == "confirmed"
    conn.close()


def test_adopted_track_unique():
    conn, sid, lid = _setup()
    svc.sync_dubs(conn, "p1")
    did = svc.list_dubs(conn, "p1")[0]["dub_id"]
    t1 = svc.add_track(conn, did, {"file_path": "/v1.wav", "duration_ms": 2000})
    t2 = svc.add_track(conn, did, {"file_path": "/v2.wav", "duration_ms": 2100})
    d = svc._dub_detail(conn, did)   # list_dubs 只带 adopted_track，完整列表用 detail
    assert d["adopted_track"]["track_id"] == t1["adopted_track"]["track_id"]
    assert len(d["tracks"]) == 2

    # 采用第二条 → 第一条自动取消
    second_id = svc._dub_detail(conn, did)["tracks"][1]["track_id"]
    svc.adopt_track(conn, second_id)
    d2 = svc._dub_detail(conn, did)
    assert d2["adopted_track"]["file_path"] == "/v2.wav"
    assert sum(1 for t in d2["tracks"] if t["adopted"]) == 1
    conn.close()


def test_confirm_requires_adopted_track():
    conn, sid, lid = _setup()
    svc.sync_dubs(conn, "p1")
    did = svc.list_dubs(conn, "p1")[0]["dub_id"]
    svc.mark_voiced(conn, did)
    with pytest.raises(ApiError) as e:
        svc.confirm_dub(conn, did)
    assert e.value.code == 20060
    conn.close()


def test_external_voice_requires_license():
    conn, sid, lid = _setup()
    with pytest.raises(ApiError) as e:
        svc.create_voice(conn, "p1", {"name": "克隆音色", "kind": "clone", "source": "用户上传"})
    assert e.value.code == 10002
    v = svc.create_voice(conn, "p1", {
        "name": "克隆音色", "kind": "clone", "source": "用户上传", "license": "本人授权",
    })
    assert v["license"] == "本人授权"
    conn.close()


def test_pending_license_voice_cannot_be_used():
    conn, sid, lid = _setup()
    v = svc.create_voice(conn, "p1", {"name": "外部音色", "kind": "preset"})
    conn.execute("UPDATE audio_voices SET status='pending_license' WHERE voice_id=?", (v["voice_id"],))
    conn.commit()
    svc.sync_dubs(conn, "p1")
    did = svc.list_dubs(conn, "p1")[0]["dub_id"]
    with pytest.raises(ApiError):
        svc.patch_dub(conn, did, {"voice_id": v["voice_id"]})
    conn.close()


def test_music_track_requires_license():
    conn, sid, lid = _setup()
    svc.sync_dubs(conn, "p1")
    did = svc.list_dubs(conn, "p1")[0]["dub_id"]
    with pytest.raises(ApiError) as e:
        svc.add_track(conn, did, {"kind": "music", "file_path": "/bgm.mp3"})
    assert e.value.code == 10002
    conn.close()


def test_stats():
    conn, sid, lid = _setup()
    svc.sync_dubs(conn, "p1")
    st = svc.stats(conn, "p1")
    assert st["total"] == 1 and st["by_status"]["unvoiced"] == 1
    conn.close()
