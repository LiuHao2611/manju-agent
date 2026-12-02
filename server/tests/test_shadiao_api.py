# -*- coding: utf-8 -*-
"""沙雕动画模块 API 测试（《沙雕动画模块-后端开发手册》§6 M6）

覆盖：meta / manifest / 素材 CRUD+上传 / 分镜 CRUD+duplicate+CSV / 设置 / 状态三件套 /
错误码 41100-41105 / 审计 log_operation / 红线（零模型依赖）。
运行：server/.venv/Scripts/python.exe -m pytest server/tests/test_shadiao_api.py -q
独立库隔离：MANJU_DB_PATH 指向 .pytest_tmp/shadiao_test.db，绝不污染活跃库。
"""
import io
import json
import os
import sys
import time

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TMP_DB = os.path.join(_SERVER, ".pytest_tmp", "shadiao_test.db")
os.environ["MANJU_DB_PATH"] = _TMP_DB
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

import db
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)


def _reset_db():
    for f in (_TMP_DB, _TMP_DB + "-journal", _TMP_DB + "-wal"):
        if os.path.exists(f):
            os.remove(f)
    db.init_db()


def setup_module(module):
    _reset_db()


def _post(path, payload):
    r = client.post(path, json=payload)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _put(path, payload):
    r = client.put(path, json=payload)
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ---------- M2：meta + manifest ----------
def test_meta_shape():
    data = client.get("/api/v1/shadiao/meta").json()["data"]
    assert data["name"] == "沙雕动画创作"
    assert set(data["stats"]) == {"assets", "storyboards", "favs"}


def test_meta_stats_reflect_db():
    _post("/api/v1/shadiao/assets", {"name": "统计用", "category": "prop", "license": "self-made"})
    data = client.get("/api/v1/shadiao/meta").json()["data"]
    assert data["stats"]["assets"] >= 1
    assert data["stats"]["storyboards"] >= 0


def test_manifest_version_and_counts():
    man = client.get("/api/v1/shadiao/manifest").json()["data"]
    assert man["version"] == "2026-09-28-v2"
    assert len(man["categories"]) == 12
    assert len(man["assets"]) == 47


def test_manifest_ids_unique():
    man = client.get("/api/v1/shadiao/manifest").json()["data"]
    ids = [a["id"] for a in man["assets"]]
    assert len(ids) == len(set(ids))


def test_manifest_licenses_valid():
    man = client.get("/api/v1/shadiao/manifest").json()["data"]
    valid = {"cc0", "cc-by", "free-commercial", "free-with-credit", "learning-only", "self-made"}
    assert {a["license"] for a in man["assets"]} <= valid


def test_manifest_role_has_parts_wardrobe():
    man = client.get("/api/v1/shadiao/manifest").json()["data"]
    role = [a for a in man["assets"] if a["id"].startswith("sd_role")]
    assert role and role[0].get("parts") and role[0].get("wardrobe")


# ---------- M3：素材 CRUD + 上传 ----------
def test_asset_create_fields_mapped():
    a = _post("/api/v1/shadiao/assets", {
        "name": "测试角色", "category": "role", "license": "self-made",
        "tags": ["Q版"], "fxKit": [{"name": "拳风", "file": "fx.svg"}]})["asset"]
    assert a["assetId"].startswith("sd_user_")
    assert a["fxKit"][0]["name"] == "拳风"
    assert a["isUser"] is True and a["usedCount"] == 0
    assert "createdAt" in a and "licenseNote" in a


def test_asset_bad_category_41100():
    r = client.post("/api/v1/shadiao/assets", json={"name": "x", "category": "nope", "license": "cc0"})
    assert r.json()["code"] == 41100 and r.status_code == 400


def test_asset_bad_license_41100():
    r = client.post("/api/v1/shadiao/assets", json={"name": "x", "category": "role", "license": "nope"})
    assert r.json()["code"] == 41100


def test_asset_update():
    a = _post("/api/v1/shadiao/assets", {"name": "改前", "category": "prop", "license": "cc0"})["asset"]
    out = _put("/api/v1/shadiao/assets/%s" % a["assetId"],
               {"name": "改后", "tags": ["t1", "t2"], "wardrobe": [{"slot": "上衣", "items": [{"name": "蓝T", "file": "t.svg"}]}]})["asset"]
    assert out["name"] == "改后" and out["tags"] == ["t1", "t2"]
    assert out["wardrobe"][0]["slot"] == "上衣"


def test_asset_not_found_41104():
    r = client.put("/api/v1/shadiao/assets/sd_user_nope", json={"name": "x"})
    assert r.json()["code"] == 41104 and r.status_code == 404


def test_asset_list():
    data = client.get("/api/v1/shadiao/assets").json()["data"]
    assert isinstance(data["assets"], list)


def test_asset_upload_svg():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#0f0"/></svg>'
    r = client.post("/api/v1/shadiao/assets/upload",
                    files={"file": ("u.svg", svg, "image/svg+xml")}, data={"category": "prop"})
    assert r.status_code == 200
    up = r.json()["data"]
    assert up["file"].startswith("/file?name=shadiao/prop/")
    assert up["ext"] == "svg" and len(up["hash"]) == 64
    assert os.path.getsize(os.path.join(_SERVER, "..", "outputs", up["file"].split("name=")[1])) == len(svg)


def test_asset_upload_bad_ext_41101():
    r = client.post("/api/v1/shadiao/assets/upload",
                    files={"file": ("x.exe", b"MZ", "application/octet-stream")}, data={"category": "prop"})
    assert r.json()["code"] == 41101


def test_asset_delete_query_flag():
    a = _post("/api/v1/shadiao/assets", {"name": "待删", "category": "prop", "license": "cc0"})["asset"]
    r = client.delete("/api/v1/shadiao/assets/%s" % a["assetId"], params={"deleteFile": "1"})
    assert r.json()["data"]["deleted"] is True
    r = client.get("/api/v1/shadiao/assets")
    assert all(x["assetId"] != a["assetId"] for x in r.json()["data"]["assets"])


# ---------- M4：分镜 ----------
def test_storyboard_create_default_row():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "默认行"})["storyboard"]
    assert sb["storyboardId"].startswith("sb_")
    assert len(sb["rows"]) == 1 and sb["rows"][0]["shot"] == "中景"
    assert sb["rows"][0]["chars"] == [] and sb["rows"][0]["sfx"] == []


def test_storyboard_uses_settings_default_dur():
    _put("/api/v1/shadiao/settings", {"defaultDur": 3})
    sb = _post("/api/v1/shadiao/storyboards", {"title": "时长"})["storyboard"]
    assert sb["rows"][0]["dur"] == 3
    _put("/api/v1/shadiao/settings", {"defaultDur": 4})


def test_storyboard_update_rows():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "u"})["storyboard"]
    rows = [
        {"shotNo": 1, "shot": "近景", "desc": "登场", "chars": ["小明"], "expressions": ["得意"],
         "lines": "哈哈", "sfx": ["boing"], "bgm": "欢快", "dur": 2, "effect": "闪白"},
        {"shotNo": 2, "shot": "远景", "desc": "跑", "chars": [], "expressions": [], "lines": "",
         "sfx": [], "bgm": "", "dur": 3, "effect": ""},
    ]
    out = _put("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"], {"title": "改名", "rows": rows})["storyboard"]
    assert out["title"] == "改名" and len(out["rows"]) == 2


def test_storyboard_active_uniqueness():
    s1 = _post("/api/v1/shadiao/storyboards", {})["storyboard"]
    s2 = _post("/api/v1/shadiao/storyboards", {})["storyboard"]
    _put("/api/v1/shadiao/storyboards/%s" % s2["storyboardId"], {"active": True})
    lst = {x["storyboardId"]: x["active"] for x in client.get("/api/v1/shadiao/storyboards").json()["data"]["storyboards"]}
    assert lst[s1["storyboardId"]] is False and lst[s2["storyboardId"]] is True


def test_storyboard_detail_and_list_without_rows():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "d"})["storyboard"]
    d = client.get("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"]).json()["data"]["storyboard"]
    assert isinstance(d["rows"], list)
    lst = client.get("/api/v1/shadiao/storyboards").json()["data"]["storyboards"]
    assert any(x["storyboardId"] == sb["storyboardId"] and x["rows"] is None for x in lst)


def test_storyboard_duplicate():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "原稿"})["storyboard"]
    rows = [{"shotNo": 1, "shot": "中景", "desc": "x", "chars": [], "expressions": [],
             "lines": "", "sfx": [], "bgm": "", "dur": 2, "effect": ""}]
    _put("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"], {"rows": rows})
    dup = client.post("/api/v1/shadiao/storyboards/%s/duplicate" % sb["storyboardId"]).json()["data"]["storyboard"]
    assert dup["storyboardId"] != sb["storyboardId"] and dup["title"].endswith("（副本）")
    assert len(dup["rows"]) == 1


def test_storyboard_not_found_41104():
    r = client.get("/api/v1/shadiao/storyboards/sb_nope")
    assert r.json()["code"] == 41104


def test_export_csv_headers_and_bom():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "导出"})["storyboard"]
    rows = [{"shotNo": 1, "shot": "特写", "desc": "哭", "chars": ["小红"], "expressions": ["难过"],
             "lines": "呜呜", "sfx": ["sob"], "bgm": "", "dur": 2, "effect": "淡出"}]
    _put("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"], {"rows": rows})
    r = client.get("/api/v1/shadiao/storyboards/%s/export-csv" % sb["storyboardId"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.content.decode("utf-8-sig").split("\n")
    assert lines[0] == "镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场"
    assert "@小红" in lines[1] and "sob" in lines[1]


def test_import_csv_replace_creates():
    csv_txt = ("\ufeff镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场\n"
               "1,特写,哭,小红,难过,呜呜,sob,,2,\n2,中景,笑,小红,开心,哈哈,boing|whoosh,,3,淡出")
    out = _post("/api/v1/shadiao/storyboards/import-csv", {"csv": csv_txt, "mode": "replace"})
    assert out["imported"] == 2
    assert out["storyboard"]["rows"][0]["chars"] == ["小红"]
    assert out["storyboard"]["rows"][1]["sfx"] == ["boing", "whoosh"]


def test_import_csv_append_to_target():
    target = _post("/api/v1/shadiao/storyboards", {"title": "追加目标"})["storyboard"]
    csv_txt = "\ufeff镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场\n1,近景,追加行,小刚,跑,嘿,,,2,"
    out = _post("/api/v1/shadiao/storyboards/import-csv",
                {"csv": csv_txt, "mode": "append", "target": target["storyboardId"]})
    assert out["storyboard"]["storyboardId"] == target["storyboardId"]
    assert out["imported"] == 1 and len(out["storyboard"]["rows"]) == 2  # 1 默认行 + 1


def test_import_csv_bad_4110x():
    r = client.post("/api/v1/shadiao/storyboards/import-csv", json={"csv": "无表头\n1,2,3", "mode": "replace"})
    assert r.json()["code"] in (41103, 41100)


def test_storyboard_delete_and_404():
    sb = _post("/api/v1/shadiao/storyboards", {"title": "删"})["storyboard"]
    r = client.delete("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"])
    assert r.json()["data"]["deleted"] is True
    assert client.delete("/api/v1/shadiao/storyboards/%s" % sb["storyboardId"]).json()["code"] == 41104


# ---------- 设置 + 状态 ----------
def test_settings_defaults():
    s = client.get("/api/v1/shadiao/settings").json()["data"]
    assert s["defaultVoice"] == "zh-CN-XiaoxiaoNeural" and s["cps"] == 4.5 and s["defaultDur"] == 4
    assert s["prefix"] == "sha_" and s["aiMark"] is True


def test_settings_update_types():
    out = _put("/api/v1/shadiao/settings", {"cps": 5.5, "defaultDur": 2.5, "prefix": "sd_", "aiMark": False})
    assert out["cps"] == 5.5 and out["defaultDur"] == 2.5 and out["prefix"] == "sd_" and out["aiMark"] is False
    _put("/api/v1/shadiao/settings", {"cps": 4.5, "defaultDur": 4, "prefix": "sha_", "aiMark": True})


def test_state_roundtrip_three_kinds():
    _put("/api/v1/shadiao/pipeline-done", {"steps": {"1": True, "2": False}})
    assert client.get("/api/v1/shadiao/pipeline-done").json()["data"]["steps"] == {"1": True, "2": False}
    _put("/api/v1/shadiao/favs", {"ids": ["sd_role_001"]})
    assert client.get("/api/v1/shadiao/favs").json()["data"]["ids"] == ["sd_role_001"]
    _put("/api/v1/shadiao/publish-check", {"done": {"1": True}})
    assert client.get("/api/v1/shadiao/publish-check").json()["data"]["done"] == {"1": True}


def test_state_invalid_payload_41100():
    r = client.put("/api/v1/shadiao/favs", json="[1,2,3]")
    assert r.json()["code"] == 41100


# ---------- M5：审计 ----------
def test_audit_log_written():
    conn = db.get_conn()
    try:
        row = db.fetch_one(conn, "SELECT COUNT(*) AS n FROM operation_logs WHERE action LIKE 'shadiao_%'")
        assert (row["n"] or 0) >= 10
    finally:
        conn.close()


def test_red_line_no_model_imports():
    import re
    files = [os.path.join(_SERVER, "shadiao_routes.py"),
             os.path.join(_SERVER, "features", "shadiao_lib.py")]
    src = "".join(io.open(p, encoding="utf-8").read() for p in files)
    bad = re.findall(r"(ai_local|online_img_gen|online_video_gen|reference_set|ollama|comfy|seedance|volcano)", src)
    assert not bad
