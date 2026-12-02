# -*- coding: utf-8 -*-
"""创意工坊·角色系统（M1）后端单测。

覆盖：建表幂等 / 内置种子 / CRUD / 内置不可删 / build_system_prompt / preview（mock LLM）。
不依赖正式库（用内存 sqlite），preview 用 monkeypatch mock creative.llm.chat_json。
"""
import os
import sys
import sqlite3

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from creative import roles as R


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return c


def test_ensure_and_seed_idempotent():
    c = _conn()
    R.ensure_role_tables(c)
    stat = R.seed_builtin_roles(c)
    assert stat["seeded"] == 2
    # 幂等：再次 seed 不应重复插入
    assert R.seed_builtin_roles(c)["seeded"] == 0
    roles = R.list_roles(c)
    assert len(roles) == 2
    assert roles[0]["builtin"] == 1
    names = {r["name"] for r in roles}
    assert "画面企划官" in names and "剧本编剧" in names


def test_crud_user_role():
    c = _conn()
    R.ensure_role_tables(c)
    R.seed_builtin_roles(c)
    role = R.create_role(c, {"name": "测试角色", "system_prompt": "你是测试"})
    assert role["role_id"].startswith("cr_")
    assert role["builtin"] == 0
    rid = role["role_id"]

    assert R.get_role(c, rid)["name"] == "测试角色"

    R.update_role(c, rid, {"name": "改后", "scope": "script"})
    upd = R.get_role(c, rid)
    assert upd["name"] == "改后"
    assert upd["scope"] == "script"

    # rules 换行字符串归一
    R.update_role(c, rid, {"rules": "准则一\n准则二\n"})
    assert R.get_role(c, rid)["rules_json"] == ["准则一", "准则二"]

    assert R.delete_role(c, rid) == 1
    assert R.get_role(c, rid) is None

    # 内置角色不可删
    assert R.delete_role(c, "cr_builtin_painter") == 0


def test_missing_field_raises():
    c = _conn()
    R.ensure_role_tables(c)
    for bad in [{"name": ""}, {"system_prompt": "x"}, {}]:
        try:
            R.create_role(c, bad)
            assert False, "should raise ValueError for %r" % bad
        except ValueError:
            pass


def test_build_system_prompt():
    c = _conn()
    R.ensure_role_tables(c)
    R.seed_builtin_roles(c)
    r = R.get_role(c, "cr_builtin_painter")
    sp = R.build_role_system_prompt(r)
    assert "画面企划官" in sp
    assert "工作准则" in sp


def test_preview_mock(monkeypatch):
    c = _conn()
    R.ensure_role_tables(c)
    R.seed_builtin_roles(c)

    import creative.llm as llm

    def fake_chat(system, user, temperature=0.8, max_tokens=1200):
        return "模拟回复：" + user

    monkeypatch.setattr(llm, "chat_json", fake_chat)

    res = R.preview_role(c, "cr_builtin_painter", "一个雨中分手的镜头")
    assert res["role_name"] == "画面企划官"
    assert "模拟回复" in res["reply"]

    # 缺 topic
    try:
        R.preview_role(c, "cr_builtin_painter", "")
        assert False
    except ValueError:
        pass

    # 不存在的角色
    try:
        R.preview_role(c, "nope", "x")
        assert False
    except KeyError:
        pass
