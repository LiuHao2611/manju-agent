# -*- coding: utf-8 -*-
"""创意工坊·技能系统（M2）单测。

机器判定：pytest 断言 + 非零退出码（遵守项目铁律，禁止人工读日志判 PASS）。
运行：server/.venv/Scripts/python.exe -m pytest tests/test_creative_skills.py -v
"""
import sys
import os
import json
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # d:/AI/manju_agent
SERVER = os.path.join(ROOT, "server")
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

from server.db import get_conn
from creative.skills import (
    ensure_skill_tables,
    seed_builtin_skills,
    list_skills,
    create_skill,
    delete_skill,
    validate_skill_ids,
)
from creative import roles as ROLES


def setup_module(module):
    conn = get_conn()
    try:
        ensure_skill_tables(conn)
        seed_builtin_skills(conn)
        ROLES.ensure_role_tables(conn)
    finally:
        conn.close()


def test_seed_has_5_builtin():
    conn = get_conn()
    try:
        items = list_skills(conn)
    finally:
        conn.close()
    builtin = [s for s in items if s["builtin"]]
    # 2 通用 + 3 剧本创作 + 6 画面企划 = 11 个内置技能
    assert len(builtin) == 11, "应灌入 11 个内置技能"
    names = {s["name"] for s in builtin}
    for n in ["词库检索", "缺词审核", "场景拆分", "节奏分析", "反转建议",
              "提示词组装", "镜头语言", "风格参考解析", "光影氛围", "构图姿势", "角色造型"]:
        assert n in names
    # 领域隔离：scopes 标记正确（空 = 通用）
    by_id = {s["skill_id"]: s for s in builtin}
    assert by_id["builtin-dict"]["scopes"] == []
    assert by_id["builtin-split"]["scopes"] == ["script"]
    assert by_id["image-prompt-gen"]["scopes"] == ["image"]


def test_create_and_delete_user_skill():
    conn = get_conn()
    try:
        uname = "测试技能_" + uuid.uuid4().hex[:8]
        sk = create_skill(conn, {"name": uname, "desc": "d", "system_extra": "ext"})
        assert sk["skill_id"].startswith("cs_")
        assert sk["builtin"] == 0
        # 同名应抛 ValueError
        try:
            create_skill(conn, {"name": uname})
            assert False, "同名技能应失败"
        except ValueError:
            pass
        # 用户技能可删
        assert delete_skill(conn, sk["skill_id"]) == 1
        # 内置不可删
        assert delete_skill(conn, "builtin-dict") == 0
    finally:
        conn.close()


def test_validate_skill_ids():
    conn = get_conn()
    try:
        ok, missing = validate_skill_ids(conn, ["builtin-dict", "builtin-split"])
        assert ok and not missing
        ok2, missing2 = validate_skill_ids(conn, ["builtin-dict", "cs_no_such"])
        assert (not ok2) and "cs_no_such" in missing2
    finally:
        conn.close()


def test_role_bind_skills_and_prompt():
    conn = get_conn()
    try:
        role = ROLES.create_role(
            conn,
            {
                "name": "技能绑定测试",
                "system_prompt": "sp",
                "skills": ["builtin-dict", "builtin-split"],
            },
        )
        rid = role["role_id"]
        back = ROLES.get_role(conn, rid)
        assert set(back["skills_json"]) == {"builtin-dict", "builtin-split"}
        # 更新技能
        ROLES.update_role(conn, rid, {"skills": ["builtin-pacing"]})
        back2 = ROLES.get_role(conn, rid)
        assert back2["skills_json"] == ["builtin-pacing"]
        # build_system_prompt 拼入技能说明
        sp = ROLES.build_role_system_prompt(back2, conn)
        assert "节奏分析" in sp
        # 清理
        conn.execute("DELETE FROM creative_roles WHERE role_id=?", (rid,))
        conn.commit()
    finally:
        conn.close()


def test_migrate_builtin_skill_ids():
    """验证旧版 cs_ 前缀 ID → 标准连字符 ID 的幂等迁移（DB 行 + 角色绑定 + 落盘目录）。"""
    import os as _os
    import sqlite3 as _sqlite
    import tempfile as _tempfile
    from creative import skills as CS

    fd, dbp = _tempfile.mkstemp(suffix=".db", dir=_os.path.join(ROOT, ".tmp"))
    _os.close(fd)
    conn = _sqlite.connect(dbp)
    conn.row_factory = _sqlite.Row
    try:
        CS.ensure_skill_tables(conn)
        # 预置旧版 cs_ 行
        for old in CS._OLD_BUILTIN_SKILL_IDS:
            conn.execute(
                "INSERT INTO creative_skills "
                "(skill_id,name,desc,tools_json,system_extra,scopes_json,builtin,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (old, "旧名", "旧描述", "[]", "旧extra", "[]", 1, 1),
            )
        # 角色绑定引用旧 ID
        conn.execute(
            "CREATE TABLE IF NOT EXISTS creative_roles "
            "(role_id TEXT PRIMARY KEY, skills_json TEXT)"
        )
        conn.execute(
            "INSERT INTO creative_roles (role_id,skills_json) VALUES (?,?)",
            ("cr_x", json.dumps(CS._OLD_BUILTIN_SKILL_IDS[:2])),
        )
        conn.commit()
        changed = CS.migrate_builtin_skill_ids(conn)
        assert changed == len(CS._OLD_BUILTIN_SKILL_IDS), "应迁移全部 11 个旧 ID"
        # 旧 ID 不再存在，新 ID 已就位
        assert conn.execute(
            "SELECT 1 FROM creative_skills WHERE skill_id=?", ("cs_builtin_dict",)
        ).fetchone() is None
        assert conn.execute(
            "SELECT 1 FROM creative_skills WHERE skill_id=?", ("builtin-dict",)
        ).fetchone() is not None
        assert conn.execute(
            "SELECT 1 FROM creative_skills WHERE skill_id=?", ("image-prompt-gen",)
        ).fetchone() is not None
        # 角色绑定同步更新
        r = conn.execute(
            "SELECT skills_json FROM creative_roles WHERE role_id=?", ("cr_x",)
        ).fetchone()
        arr = json.loads(r["skills_json"])
        assert "builtin-dict" in arr and "builtin-missing" in arr
        assert "cs_builtin_dict" not in arr and "cs_builtin_missing" not in arr
        # 幂等：再次迁移不应产生变化
        assert CS.migrate_builtin_skill_ids(conn) == 0
    finally:
        conn.close()
        _os.remove(dbp)
