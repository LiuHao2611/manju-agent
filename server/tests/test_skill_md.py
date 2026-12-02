# -*- coding: utf-8 -*-
"""创意工坊·标准 Agent Skills（SKILL.md）解析/渲染/导入/导出 单测。

机器判定：pytest 断言 + 非零退出码（遵守项目铁律）。
运行：server/.venv/Scripts/python.exe -m pytest tests/test_skill_md.py -v
"""
import sys
import os
import io
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "server")
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

from creative import skill_md as SKILL_MD
from creative import skills as CS
from server.db import get_conn


def test_parse_render_roundtrip():
    name = SKILL_MD.skill_id_to_name("cs_image_prompt_gen")  # image-prompt-gen
    assert name == "image-prompt-gen"
    md = SKILL_MD.render_skill_md(
        name=name,
        description="把画面描述转换成英文提示词。当用户需要生图提示词时使用。",
        body="你可以使用「提示词组装」能力……",
        license="Proprietary",
        version="1.0.0",
        scopes=["image"],
        display_name="提示词组装",
    )
    p = SKILL_MD.parse_skill_md(md)
    assert p["name"] == "image-prompt-gen"
    assert p["display_name"] == "提示词组装"
    assert p["scopes"] == ["image"]
    assert p["license"] == "Proprietary"
    assert p["version"] == "1.0.0"
    assert p["description"].startswith("把画面描述转换成英文提示词")
    assert "提示词组装" in p["body"]


def test_parse_description_with_colon_and_quotes():
    # description 含冒号与引号，render 会加引号包裹，parse 应正确去引号还原
    desc = '当用户说"帮我写脚本": 用于场景拆分。'
    md = SKILL_MD.render_skill_md(
        name="scene-split", description=desc, body="正文", scopes=["script"],
        display_name="场景拆分",
    )
    p = SKILL_MD.parse_skill_md(md)
    assert p["description"] == desc, "含冒号/引号的 description 应完整还原"
    assert p["scopes"] == ["script"]


def test_parse_no_frontmatter_treats_all_as_body():
    p = SKILL_MD.parse_skill_md("# 纯正文没有 frontmatter\n随便写")
    assert p["name"] == ""
    assert "纯正文" in p["body"]


def test_import_zip_parses_skill_md_and_export():
    sid = "cs_test_import_" + uuid.uuid4().hex[:8]
    md = SKILL_MD.render_skill_md(
        name="test-skill", description="导入测试描述", body="指令正文",
        scopes=["image"], display_name="导入测试技能",
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SKILL.md", md)
        zf.writestr("references/guide.md", "# 参考文档")
    raw = buf.getvalue()

    # 落盘（模拟导入端点行为）
    bp = CS.save_skill_bundle(sid, raw, "test.skill")
    assert bp, "技能包应成功落盘"
    md_path = CS.read_bundle_resource(bp, "SKILL.md")
    assert md_path and os.path.isfile(md_path), "应能从包内读到 SKILL.md"
    parsed = SKILL_MD.parse_skill_md(open(md_path, encoding="utf-8").read())
    assert parsed["display_name"] == "导入测试技能"
    assert parsed["scopes"] == ["image"]

    # 建记录后导出
    conn = get_conn()
    try:
        CS.ensure_skill_tables(conn)
        CS.create_skill(
            conn,
            {"name": "导入测试技能", "desc": "导入测试描述",
             "system_extra": "指令正文", "scopes": ["image"]},
            skill_id=sid, bundle_path=bp,
        )
        zip_out = CS.export_skill_bundle_zip(conn, sid)
        assert zip_out, "导出应返回 zip 字节"
        with zipfile.ZipFile(io.BytesIO(zip_out)) as zf:
            names = zf.namelist()
            assert "SKILL.md" in names, "导出包应含 SKILL.md"
            assert "references/guide.md" in names, "导出包应含子目录资源"
            exported_md = SKILL_MD.parse_skill_md(zf.read("SKILL.md").decode("utf-8"))
            assert exported_md["display_name"] == "导入测试技能"
    finally:
        conn.close()
        CS._remove_bundle_dir(bp)
        conn2 = get_conn()
        conn2.execute("DELETE FROM creative_skills WHERE skill_id=?", (sid,))
        conn2.commit()
        conn2.close()


def test_builtin_skill_md_files_materialized():
    # seed 会落盘内置 SKILL.md；验证文件存在且可解析
    from creative import roles as ROLES
    conn = get_conn()
    try:
        CS.ensure_skill_tables(conn)
        CS.seed_builtin_skills(conn)
        ROLES.ensure_role_tables(conn)
    finally:
        conn.close()
    for s in CS._BUILTIN_SKILLS:
        path = CS._builtin_skill_md_path(s["skill_id"])
        assert os.path.isfile(path), "内置技能应落盘 SKILL.md: %s" % s["skill_id"]
        p = SKILL_MD.parse_skill_md(open(path, encoding="utf-8").read())
        assert p["name"], "SKILL.md 应有规范 name: %s" % s["skill_id"]
        assert p["description"], "SKILL.md 应有 description: %s" % s["skill_id"]
