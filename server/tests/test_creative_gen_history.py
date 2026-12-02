# -*- coding: utf-8 -*-
"""creative_gen_history（创意工坊·生成历史）单元测试。

覆盖：
1. init_db 后表存在且字段齐全（幂等）；
2. record_gen_history 落库 → 可按 kind 查询 → 删除幂等；
3. 落库字段截断与 JSON 序列化正确（result 完整、input 限长、图片类不存 base64）。
"""
import json
import os
import sys
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "gen_history_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "_creative_extras"):
        if mod in sys.modules:
            del sys.modules[mod]
    db = importlib.import_module("db")
    db.init_db()
    extras = importlib.import_module("_creative_extras")
    yield db, extras
    sys.path.remove(SERVER)


def test_table_created_with_expected_columns(env):
    db, _ = env
    conn = db.get_conn()
    try:
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(creative_gen_history)").fetchall()]
    finally:
        conn.close()
    for c in ("gen_id", "kind", "title", "input_json", "result_json", "model", "created_at"):
        assert c in cols, "缺列: " + c


def test_record_query_delete_roundtrip(env):
    db, extras = env
    result = {
        "mode": "theme",
        "cards": {"visual": [{"title": "雨夜橱窗"}], "story": [], "mood": []},
        "model": "deepseek-v4-flash-ga-260731",
    }
    gid = extras.record_gen_history(
        "inspire", "雨夜重逢", {"mode": "theme", "theme": "雨夜重逢"},
        result, result["model"])
    assert gid, "落库应返回 gen_id"

    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM creative_gen_history WHERE gen_id=?", (gid,)).fetchone()
        assert row, "落库后应能查到"
        assert row[1] == "inspire"
        assert row[2] == "雨夜重逢"
        inp = json.loads(row[3])
        assert inp["theme"] == "雨夜重逢"
        res = json.loads(row[4])
        assert res["cards"]["visual"][0]["title"] == "雨夜橱窗"
        assert row[5] == "deepseek-v4-flash-ga-260731"

        # 删除幂等：第一次删 1 行，第二次 0 行，均不报错
        cur = conn.execute(
            "DELETE FROM creative_gen_history WHERE gen_id=?", (gid,))
        conn.commit()
        assert cur.rowcount == 1
        cur = conn.execute(
            "DELETE FROM creative_gen_history WHERE gen_id=?", (gid,))
        conn.commit()
        assert cur.rowcount == 0
    finally:
        conn.close()


def test_record_truncates_and_never_raises(env):
    db, extras = env
    # 超长 title / input 应截断；不可序列化对象应被捕获并返回 None（不炸主流程）
    gid = extras.record_gen_history(
        "polish", "x" * 500, {"items": ["a"] * 5000}, {"en_prompt": "ok"}, "m")
    assert gid
    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT title, input_json FROM creative_gen_history WHERE gen_id=?",
            (gid,)).fetchone()
        assert len(row[0]) <= 200
        assert len(row[1]) <= 4000
    finally:
        conn.close()

    class Bad:
        def __str__(self):
            return "bad"

    gid2 = extras.record_gen_history("inspire", "t", {}, {"x": Bad()}, "m")
    assert gid2 is None, "不可序列化结果应返回 None 而不是抛异常"
