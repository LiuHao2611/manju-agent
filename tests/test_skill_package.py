#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验收：项目级 skill `manju-dev-guard` 的结构完整性与「可导入性」。

背景（回归来源）：
    2026-09-18 平台「导入技能」报错
        Nested mappings are not allowed in compact mappings at line 2, column 14:
        description: This skill must be loaded before ANY development, ...
    根因：SKILL.md 的 YAML frontmatter 中 `description` 为未加引号的普通标量，
    值内出现 `Triggers: "..."` 这类「冒号+空格」，被 YAML 解析为嵌套映射 -> 导入失败。
    修复：description 改为块标量 `>-`，并移除值内双引号。

本测试把该失败模式固化为断言，任何一个环节回归都会以非零退出码失败。

运行：
    python tests/test_skill_package.py          # 独立运行
    pytest tests/test_skill_package.py -q       # pytest
"""

from __future__ import annotations

import ast
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / ".workbuddy" / "skills" / "manju-dev-guard"
SKILL_MD = SKILL_DIR / "SKILL.md"
ZIP_PATH = ROOT / "manju-dev-guard.zip"

REQUIRED_FILES = [
    SKILL_DIR / "SKILL.md",
    SKILL_DIR / "references" / "redlines.md",
    SKILL_DIR / "references" / "checklist.md",
    SKILL_DIR / "scripts" / "preflight_check.py",
]

_frontmatter_re = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)


def _parse_frontmatter(text: str) -> dict:
    """抽取并解析 SKILL.md frontmatter（用真 YAML 解析器，不使用自造正则近似）。"""
    m = _frontmatter_re.match(text)
    assert m, "SKILL.md 必须以 `---` 开头的 YAML frontmatter 起始"
    block = m.group(1)
    try:
        import yaml  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        raise AssertionError("缺少 PyYAML，无法做机器判定（pip install pyyaml）")
    data = yaml.safe_load(block)
    assert isinstance(data, dict), f"frontmatter 解析结果必须是 mapping，实际 {type(data).__name__}"
    return data


def test_skill_dir_and_files_exist() -> None:
    """skill 目录与四个必需文件齐全。"""
    assert SKILL_DIR.is_dir(), f"skill 目录不存在：{SKILL_DIR}"
    missing = [str(p) for p in REQUIRED_FILES if not p.is_file()]
    assert not missing, f"缺少必需文件：{missing}"


def test_frontmatter_parses_and_values_are_scalars() -> None:
    """【核心回归】frontmatter 可被 YAML 解析，且顶层值均为标量（非嵌套 mapping/list）。

    `description` 若为未加引号的普通标量且内含 `: `，会被解析成嵌套 mapping
    -> 导入端报 'Nested mappings are not allowed in compact mappings'。
    """
    text = SKILL_MD.read_text(encoding="utf-8")
    data = _parse_frontmatter(text)

    nested = {k: type(v).__name__ for k, v in data.items() if isinstance(v, (dict, list))}
    assert not nested, f"frontmatter 顶层值不得为嵌套结构（会导致导入失败）：{nested}"

    assert data.get("name") == "manju-dev-guard", f"name 不符：{data.get('name')!r}"
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", data["name"]), "name 只允许小写字母/数字/连字符"

    desc = data.get("description")
    assert isinstance(desc, str), f"description 必须是字符串，实际 {type(desc).__name__}"
    assert len(desc.strip()) >= 40, "description 过短，不利于触发匹配"
    assert data.get("agent_created") is True, "agent_created 应为 true"


def test_description_line_satisfies_both_parsers() -> None:
    """回归守卫：description 的写法必须同时满足两类解析器。

    1) 严格 YAML（导入端 serde_yaml）：内联值必须加引号，否则值内 `冒号+空格`
       会被判为嵌套映射 -> "Nested mappings are not allowed in compact mappings"。
    2) 官方 quick_validate：用 `re.search(r'description:\\s*(.+)')` **按行抓原文**，
       因此值必须与键同行（块标量 `>-` 的指示符自带 `>` 会被拒），且原文不得含尖括号。
    """
    text = SKILL_MD.read_text(encoding="utf-8")
    m = _frontmatter_re.match(text)
    assert m, "frontmatter 缺失"
    block = m.group(1)
    line = next((ln for ln in block.splitlines() if ln.startswith("description:")), None)
    assert line is not None, "description 必须与键在同一行（官方校验器按行抓取）"

    raw = line[len("description:"):].strip()
    assert raw, "description 不能为空"
    assert "<" not in raw and ">" not in raw, (
        "description 不得含尖括号 < 或 >（官方 quick_validate 会拒绝；块标量 `>-` 因此不可用）"
    )
    quoted = len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'"
    if not quoted:
        assert not re.search(r":\s", raw), (
            "未加引号的内联值含 `冒号+空格`，会被严格 YAML 判为嵌套映射而导入失败；"
            "请改为单行双引号字符串"
        )


def test_preflight_script_is_valid_python() -> None:
    """预检脚本必须是合法 Python（可被解析、可 import 语法级通过）。"""
    src = (SKILL_DIR / "scripts" / "preflight_check.py").read_text(encoding="utf-8")
    ast.parse(src, filename="preflight_check.py")


def test_official_validator_passes() -> None:
    """调用 skill-creator 官方校验器 validate_skill 做一次权威判定。"""
    base = (
        Path.home()
        / ".workbuddy"
        / "plugins"
        / "cache"
        / "workbuddy-builtin"
        / "skill-skill-creator"
    )
    cands = sorted(base.glob("*/scripts")) if base.is_dir() else []
    if not cands:
        print("[SKIP] 未找到 skill-creator 校验器，跳过官方校验")
        return
    sys.path.insert(0, str(cands[-1]))
    from quick_validate import validate_skill  # noqa: PLC0415

    valid, message = validate_skill(SKILL_DIR)
    assert valid, f"官方校验未通过：{message}"


def test_zip_is_importable_artifact() -> None:
    """分发包 zip 存在、完整、结构正确，且其中 SKILL.md frontmatter 同样可解析。"""
    if not ZIP_PATH.is_file():
        print("[SKIP] 尚未打包 manju-dev-guard.zip，跳过分发件校验")
        return

    with zipfile.ZipFile(ZIP_PATH) as zf:
        assert zf.testzip() is None, "zip 损坏"
        names = set(zf.namelist())
        expect = {
            "manju-dev-guard/SKILL.md",
            "manju-dev-guard/references/redlines.md",
            "manju-dev-guard/references/checklist.md",
            "manju-dev-guard/scripts/preflight_check.py",
        }
        assert expect <= names, f"zip 缺少条目：{sorted(expect - names)}"
        # zip 内 frontmatter 必须与源文件一致且可解析
        inner = zf.read("manju-dev-guard/SKILL.md").decode("utf-8")
        data = _parse_frontmatter(inner)
        assert data.get("name") == "manju-dev-guard"
        assert isinstance(data.get("description"), str)


def _main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {fn.__name__}\n        -> {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {fn.__name__}\n        -> {type(e).__name__}: {e}")
    print(f"\n{'=' * 56}\n结果：{len(tests) - failed}/{len(tests)} 通过，{failed} 失败")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())
