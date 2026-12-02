# -*- coding: utf-8 -*-
"""创作工作台 · 成品文件「Markdown 人读 + JSON 原始」双写与渲染单测。

覆盖需求（2026-09-28）：「JSON 文件无法直观查看剧本，改成 md 格式文件。」
- render_output_md：纯函数，script / plan / image 三种 scope 的 Markdown 渲染
- 降级：数据残缺 / 非 dict → 不抛异常，返回可读兜底（CLOSE-02 不静默吞）
- write_output_file：双写 {oid}.md + {oid}.json，返回 .md 相对路径
- read_output_md：.md 缺失时用 .json 即时渲染（兼容改造前的旧记录）；都没有 → None
- 原子写：无 .part 残留（OPS-01）

约束：纯本地单测，不连业务服务（:7788）、不调模型、不触碰真实库。
"""
import json
import os
import shutil
import tempfile

from pathlib import Path

import pytest

from creative import sessions as S
from creative.output_md import render_output_md


# ----------------------------------------------------------------------
# 夹具：把成品落盘目录重定向到 D 盘临时目录（绝不写真实 outputs/workbench）
# 注意：不用 pytest 的 tmp_path —— 它建在系统 TEMP（C 盘），违反 FS-01/FS-03。
# ----------------------------------------------------------------------
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TMP_ROOT = os.path.join(_REPO, ".tmp", "pytest-out")


@pytest.fixture()
def out_dir(monkeypatch):
    os.makedirs(_TMP_ROOT, exist_ok=True)
    d = tempfile.mkdtemp(prefix="omd-", dir=_TMP_ROOT)
    monkeypatch.setattr(S, "WORKBENCH_OUT_DIR", d)
    try:
        yield Path(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _script_data():
    return {
        "scope": "script",
        "round": 1,
        "model": "deepseek-test",
        "tool_calls": 3,
        "logline": "一句话梗概：少年在雨夜拾到一枚会说话的铜钱。",
        "beats": [
            {"name": "起", "content": "少年在旧货摊翻出铜钱。"},
            {"name": "承", "content": "铜钱开口，自称债主。"},
            {"name": "转", "content": "追兵突至，铜钱发热显形。"},
            {"name": "合", "content": "少年把铜钱埋回原地，雨停。"},
        ],
        "scenes": [
            {
                "no": 1,
                "location": "旧货摊",
                "time": "黄昏",
                "characters": ["阿铜", "摊主"],
                "action": "阿铜拨开一串铜锁，指尖碰到温热的铜钱。",
                "dialogue": "摊主：这东西不卖。\n阿铜：我就要它。",
            },
        ],
        "characters": [
            {"name": "阿铜", "motivation": "想把母亲的遗物换回来", "trait": "嘴硬心软"},
        ],
        "used_tags": ["雨夜", {"zh": "铜钱", "en": "copper coin"}],
        "missing_tags": ["霓虹"],
    }


def _plan_data():
    return {
        "scope": "plan",
        "round": 2,
        "shots": [
            {"no": 1, "shot_type": "特写", "camera": "手持", "angle": "俯拍",
             "action": "铜钱在掌心微微发烫。", "dialogue": "阿铜：别说话。"},
            {"no": 2, "shot_type": "中景", "camera": "固定", "action": "雨幕里的人影走近。"},
        ],
    }


def _image_data():
    return {
        "scope": "image",
        "round": 1,
        "groups": [
            {"title": "主图", "zh": "雨夜街头，少年握着一枚铜钱",
             "negative": "多余手指", "en": "rainy night street, boy holding a copper coin"},
        ],
        "used_tags": ["雨夜"],
    }


# ----------------------------------------------------------------------
# 1. 渲染：三种 scope
# ----------------------------------------------------------------------
def test_render_script_has_all_sections():
    md = render_output_md(_script_data())
    assert md.startswith("# 剧本 · 第 1 轮 · deepseek-test")
    assert "## 梗概" in md
    assert "> 一句话梗概" in md
    assert "## 起承转合" in md
    for name in ("起", "承", "转", "合"):
        assert "### %s" % name in md
    assert "## 分场（1）" in md
    assert "### 场 1 · 旧货摊 · 黄昏 · 阿铜、摊主" in md
    # 多行台词每行都要带 '>' 前缀，否则 Markdown 只渲染第一行
    assert "> 摊主：这东西不卖。\n> 阿铜：我就要它。" in md
    assert "## 人物（1）" in md
    assert "- 动机：想把母亲的遗物换回来" in md
    assert "- 特质：嘴硬心软" in md
    # 词条 dict 取 zh；命中/缺失与元信息
    assert "命中词（2）：雨夜、铜钱" in md
    assert "缺失词（1）：霓虹" in md
    assert "元信息：工具调用 3 次 · 轮次 1 · 模型 deepseek-test" in md


def test_render_plan_has_shots():
    md = render_output_md(_plan_data())
    assert md.startswith("# 分镜 · 第 2 轮")
    assert "## 分镜（2）" in md
    assert "### 镜 1 · 特写 · 手持 · 俯拍" in md
    assert "> 阿铜：别说话。" in md
    # 第 2 镜无 shot_type/camera/angle → 标题不带分隔符残留
    assert "### 镜 2 · 中景 · 固定\n" in md


def test_render_image_groups_and_legacy_shape():
    md = render_output_md(_image_data())
    assert md.startswith("# 画面提示词")
    assert "## 主图" in md
    assert "**中文**：雨夜街头，少年握着一枚铜钱" in md
    assert "**负面词**：多余手指" in md
    assert "```text\nrainy night street, boy holding a copper coin\n```" in md

    # 旧 JSON 形态（prompt_en / prompt_zh 顶层单组）必须仍可渲染
    legacy = {"scope": "image", "prompt_zh": "旧形态中文", "prompt_en": "legacy english"}
    md2 = render_output_md(legacy)
    assert "## 组 1" in md2
    assert "旧形态中文" in md2
    assert "legacy english" in md2


def test_render_defaults_to_image_scope_when_missing():
    md = render_output_md({"zh": "无 scope 字段"})
    assert md.startswith("# 画面提示词")


def test_render_image_degraded_answer_fallback():
    """模型未按 ``` 约定输出提示词组时，agent 把整段回答同时放 answer 与 prompt_zh。

    此时必须标成「原文回答」，绝不能标成「**中文**：<散文>」（误导读者以为那是提示词）。
    """
    answer = "这是模型自由作答的一段话，没有代码块。"
    md = render_output_md({
        "scope": "image",
        "groups": [],
        "answer": answer,
        "prompt_zh": answer,       # agent 降级路径的真实形态
    })
    assert "## 原文回答" in md
    assert answer in md
    assert "**中文**" not in md


def test_render_image_skips_fully_empty_groups():
    """全空组不产出空标题（避免「## 组 2」下什么都没有）；有 answer 则兜底呈现。"""
    md = render_output_md({"scope": "image", "groups": [
        {"title": "主图", "en": "a cat"}, {"title": "空组", "en": "", "zh": ""}]})
    assert "## 主图" in md
    assert "空组" not in md

    md2 = render_output_md({"scope": "image", "groups": [{"title": "空组", "en": ""}],
                            "answer": "兜底文本"})
    assert "## 原文回答" in md2
    assert "兜底文本" in md2


# ----------------------------------------------------------------------
# 2. 降级：残缺输入不抛异常（CLOSE-02）
# ----------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    None,
    {},
    "not-a-dict",
    123,
    {"scope": "script", "beats": "should-be-list"},
    {"scope": "script", "scenes": [None, "x", {"no": 1}]},
    {"scope": "plan", "shots": {"not": "list"}},
    {"scope": "image", "groups": [None, {}]},
])
def test_render_never_raises_and_is_readable(bad):
    md = render_output_md(bad)
    assert isinstance(md, str)
    # 任何路径都要产出「一级标题 + 分隔线收尾」的可直读文本
    assert md.lstrip().startswith("#")
    assert "\n---\n" in md or "```json" in md


def test_render_does_not_mutate_input():
    data = _script_data()
    snapshot = json.dumps(data, ensure_ascii=False, sort_keys=True)
    render_output_md(data)
    assert json.dumps(data, ensure_ascii=False, sort_keys=True) == snapshot


# ----------------------------------------------------------------------
# 3. 落盘：双写 .md + .json
# ----------------------------------------------------------------------
def test_write_output_file_double_writes_md_and_json(out_dir):
    data = _script_data()
    rel = S.write_output_file("cs_test", "co_test", data)

    assert rel == "workbench/cs_test/co_test.md"          # 主文件是 Markdown
    md_fp = out_dir / "cs_test" / "co_test.md"
    js_fp = out_dir / "cs_test" / "co_test.json"
    assert md_fp.exists() and js_fp.exists()

    assert md_fp.read_text(encoding="utf-8") == render_output_md(data)
    assert json.loads(js_fp.read_text(encoding="utf-8")) == data   # 程序消费端数据无损

    # OPS-01：原子写不留 .part 半截文件
    assert not list((out_dir / "cs_test").glob("*.part"))


def test_write_output_file_overwrites_idempotently(out_dir):
    S.write_output_file("cs_test", "co_test", _script_data())
    S.write_output_file("cs_test", "co_test", _plan_data())      # 同 oid 重写（幂等）
    js = json.loads((out_dir / "cs_test" / "co_test.json").read_text(encoding="utf-8"))
    assert js["scope"] == "plan"
    assert sorted(p.name for p in (out_dir / "cs_test").iterdir()) == ["co_test.json", "co_test.md"]


# ----------------------------------------------------------------------
# 4. 读取：md 优先；缺失则用 json 即时渲染（兼容旧记录）；都无 → None
# ----------------------------------------------------------------------
def test_read_output_md_prefers_existing_md(out_dir):
    data = _script_data()
    S.write_output_file("cs_test", "co_test", data)
    (out_dir / "cs_test" / "co_test.md").write_text("# 人工改过的 MD\n", encoding="utf-8")
    assert S.read_output_md("cs_test", "co_test") == "# 人工改过的 MD\n"


def test_read_output_md_falls_back_to_json_for_legacy_records(out_dir):
    """改造前只有 .json 的历史记录 → 必须能即时渲染出 MD（用户历史会话可见）。"""
    p = out_dir / "cs_test"
    p.mkdir(parents=True, exist_ok=True)
    (p / "co_legacy.json").write_text(
        json.dumps(_script_data(), ensure_ascii=False), encoding="utf-8")

    md = S.read_output_md("cs_test", "co_legacy")
    assert md is not None
    assert md.startswith("# 剧本")
    assert "## 起承转合" in md
    assert "## 分场（1）" in md


def test_read_output_md_returns_none_when_nothing_exists(out_dir):
    assert S.read_output_md("cs_none", "co_none") is None


def test_read_output_md_returns_none_on_corrupt_json(out_dir):
    p = out_dir / "cs_test"
    p.mkdir(parents=True, exist_ok=True)
    (p / "co_bad.json").write_text("{ this is not json", encoding="utf-8")
    assert S.read_output_md("cs_test", "co_bad") is None


# ----------------------------------------------------------------------
# 5. 路径解析工具
# ----------------------------------------------------------------------
def test_abs_path_helpers_point_into_out_dir(out_dir):
    md_abs = S.output_md_abs("cs_test", "co_test")
    js_abs = S.output_file_abs("cs_test", "co_test")
    assert os.path.isabs(md_abs) and os.path.isabs(js_abs)
    assert os.path.normpath(md_abs) == os.path.normpath(
        os.path.join(str(out_dir), "cs_test", "co_test.md"))
    assert os.path.normpath(js_abs) == os.path.normpath(
        os.path.join(str(out_dir), "cs_test", "co_test.json"))
