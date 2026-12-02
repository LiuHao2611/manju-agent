# -*- coding: utf-8 -*-
"""创意工坊·内置 Skills 全面规范化校验（对齐 skills.md 附件规范）。

机器判定（非零退出）：逐技能校验 SKILL.md 是否符合 Agent Skills 开放规范：
  - name（=技能ID=文件夹名）：仅小写字母+数字+连字符，长度 3-64，无首尾/连续连字符
  - description：长度 1-1024，且为「触发式描述」（含场景/触发条件线索）
  - license / metadata(author+version) 齐全
  - 三者一致：文件夹名 == skill_id == SKILL.md name
  - 全局 name 唯一
  - 正文（system_extra）非空
  - render → parse 往返一致
  - 技能清单（含触发描述）已注入 build_role_system_prompt（运行时 description 真正生效）
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "server")
sys.path.insert(0, ROOT)
sys.path.insert(0, SERVER)

from server.db import get_conn
from creative import skills as CS
from creative import skill_md as SKILL_MD
from creative import roles as ROLES

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$")
TRIGGER_CUES = ("当", "需要", "时", "若", "使用", "请求", "用户")


def _builtin_rows(conn):
    return conn.execute(
        "SELECT * FROM creative_skills WHERE builtin=1 ORDER BY skill_id"
    ).fetchall()


def test_all_builtin_skills_spec_compliant():
    conn = get_conn()
    try:
        rows = _builtin_rows(conn)
        assert rows, "应有内置技能"
        names_seen = {}
        for r in rows:
            sid = r["skill_id"]
            # 1) 文件夹名 == skill_id
            folder = os.path.join(ROOT, "data", "creative_skills", sid)
            assert os.path.isdir(folder), "技能目录缺失: %s" % sid
            # 2) 读取并解析 SKILL.md
            md_path = os.path.join(folder, "SKILL.md")
            assert os.path.isfile(md_path), "SKILL.md 缺失: %s" % sid
            with open(md_path, "r", encoding="utf-8") as f:
                md = f.read()
            p = SKILL_MD.parse_skill_md(md)
            # 3) name 规范
            nm = p.get("name") or ""
            assert NAME_RE.match(nm), "name 不符合规范(小写+数字+连字符): %s" % nm
            assert 3 <= len(nm) <= 64, "name 长度应在 3-64: %s(%d)" % (nm, len(nm))
            # 4) 三者一致：文件夹名 == skill_id == SKILL.md name
            assert nm == sid, "SKILL.md name(%s) 应等于 skill_id(%s)" % (nm, sid)
            # 5) description 规范 + 触发式
            desc = p.get("description") or ""
            assert 1 <= len(desc) <= 1024, "description 长度应 1-1024: %s(%d)" % (sid, len(desc))
            assert any(c in desc for c in TRIGGER_CUES), (
                "description 应为触发式(含场景/触发线索): %s" % sid
            )
            # 6) license + metadata(author/version)
            assert (p.get("license") or "").strip(), "license 必填: %s" % sid
            assert (p.get("author") or "").strip(), "metadata.author 必填: %s" % sid
            assert (p.get("version") or "").strip(), "metadata.version 必填: %s" % sid
            # 7) 正文非空
            assert (p.get("body") or "").strip(), "技能正文(system_extra)非空: %s" % sid
            # 8) name 全局唯一
            assert nm not in names_seen, "name 重复: %s" % nm
            names_seen[nm] = sid
            # 9) DB desc 与文件一致（seed 已同步）
            assert (r["desc"] or "").strip() == desc, "DB desc 与 SKILL.md 不一致: %s" % sid
        # 数量与预期一致
        assert len(rows) == 11, "内置技能应为 11 个，实际 %d" % len(rows)
    finally:
        conn.close()


def test_skill_md_render_parse_roundtrip():
    conn = get_conn()
    try:
        rows = _builtin_rows(conn)
        for r in rows:
            src = {
                "name": r["name"],
                "description": r["desc"] or "",
                "license": "Proprietary",
                "version": "1.0.0",
                "author": "manju-agent",
                "scopes": CS._safe_scopes({"scopes": (r["scopes_json"] and __import__("json").loads(r["scopes_json"])) or []}),
                "display_name": r["name"],
                "body": r["system_extra"] or "",
            }
            rendered = SKILL_MD.render_skill_md(
                name=SKILL_MD.skill_id_to_name(r["skill_id"]),
                description=src["description"],
                body=src["body"],
                license=src["license"],
                version=src["version"],
                author=src["author"],
                scopes=src["scopes"],
                display_name=src["display_name"],
            )
            p2 = SKILL_MD.parse_skill_md(rendered)
            assert p2["name"] == SKILL_MD.skill_id_to_name(r["skill_id"])
            assert p2["description"] == src["description"]
            assert p2["license"] == "Proprietary"
            assert p2["author"] == "manju-agent"
            assert p2["version"] == "1.0.0"
            assert p2["body"] == src["body"]
    finally:
        conn.close()


def test_skills_manifest_injected_to_system_prompt():
    """验证运行时 build_role_system_prompt 会把技能触发描述注入系统提示词
    （skills.md 规范：description 是 LLM 判断是否调用的依据）。"""
    conn = get_conn()
    try:
        sid = "image-prompt-gen"
        role = {
            "system_prompt": "你是创意助手。",
            "rules_json": [],
            "tools_json": [],
            "skills_json": [sid],
            "mcp_json": [],
        }
        sp = ROLES.build_role_system_prompt(role, conn)
        assert "可用技能" in sp, "系统提示词应包含技能清单段"
        # 该技能的触发描述（含『当...时使用』）应出现在提示词中
        s = CS.get_skill(conn, sid)
        assert s["desc"] in sp, "技能触发描述应注入系统提示词: %s" % sid
    finally:
        conn.close()
