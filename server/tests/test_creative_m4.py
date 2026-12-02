# -*- coding: utf-8 -*-
"""M4 联动闭环单元测试：灵感收藏 / 我的配方 / 导演监督（机器判定，非零退出）。

运行：server/.venv/Scripts/python -m pytest server/tests/test_creative_m4.py -v
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))
os.environ["MANJU_DB_PATH"] = ":memory:"

from server import db
from creative import sessions as S
from creative import collector as CL
from creative import recipe as RC
from creative import director as DR


def test_collector_crud_and_fall():
    conn = db.get_conn()
    S.ensure_session_tables(conn)
    sid = S.create_session(conn, title="t", mode="主题", input_data={"text": "a"})["session_id"]
    iid = CL.collect_item(conn, sid, "成品", {"zh": "旗袍", "en": "qipao"},
                          [{"zh": "旗袍", "en": "cheongsam"}])
    items = CL.list_collection(conn)
    assert len(items) == 1, "应收藏 1 条"
    assert items[0]["item_type"] == "成品"
    assert items[0]["origin_tags"][0]["zh"] == "旗袍"
    r = CL.fall_into_project(conn, iid, "proj1", "角色卡")
    assert r["project_id"] == "proj1" and r["purpose"] == "角色卡"
    # 重新读取确认 project_id 已落库
    it = CL.get_collection_item(conn, iid)
    assert it["project_id"] == "proj1"
    CL.delete_collection_item(conn, iid)
    assert CL.list_collection(conn) == []


def test_recipe_crud():
    conn = db.get_conn()
    S.ensure_session_tables(conn)
    rid = RC.save_recipe(conn, "旗袍风", tag_ids=["旗袍"], note="n")
    rs = RC.list_recipes(conn)
    assert len(rs) == 1 and rs[0]["name"] == "旗袍风"
    assert rs[0]["tag_ids"] == ["旗袍"]
    RC.delete_recipe(conn, rid)
    assert RC.list_recipes(conn) == []


def test_director_review_pushes_record():
    conn = db.get_conn()
    S.ensure_session_tables(conn)
    sid = S.create_session(conn, title="t", mode="主题", input_data={"text": "旗袍女子"})["session_id"]
    S.add_node(conn, sid, "意图解析", title="理解意图", status="完成",
               content={"elements": {"subject": "旗袍女子", "style": "电影感"}})
    S.add_node(conn, sid, "提示词产出", title="提示词", status="完成",
               content={"prompt_zh": "旗袍女子电影感",
                         "prompt_en": "a woman in qipao cinematic",
                         "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
                         "missing_tags": []})
    r = DR.director_review_creation(conn, sid)
    assert r["verdict"] in ("通过", "警告", "建议重做"), "导演应给出结论"
    recs = S.list_records(conn, sid)
    assert any(rec["type"] == "思考" and "导演点评" in (rec["summary"] or "")
               for rec in recs), "导演点评应写入思考流"


def test_director_review_detects_missing_subject():
    conn = db.get_conn()
    S.ensure_session_tables(conn)
    sid = S.create_session(conn, title="t", mode="主题", input_data={"text": "旗袍女子"})["session_id"]
    S.add_node(conn, sid, "意图解析", title="理解意图", status="完成",
               content={"elements": {"subject": "旗袍女子", "style": "电影感"}})
    # 提示词未体现主体 → 应被警告/建议重做
    S.add_node(conn, sid, "提示词产出", title="提示词", status="完成",
               content={"prompt_zh": "电影感画面", "prompt_en": "cinematic scene",
                         "used_tags": [], "missing_tags": []})
    r = DR.director_review_creation(conn, sid)
    assert r["verdict"] != "通过", "未体现主体应不通过"
    assert any("主体" in i for i in r["issues"]), "应指出未体现主体"
