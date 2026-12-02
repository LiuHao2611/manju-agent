# -*- coding: utf-8 -*-
"""Regression test: 创意工坊 Workbench.vue 的成品卡（剧本卡/分镜卡/画面卡）展开后必须可滚动。

Bug: `.out-body` 曾设置 `pointer-events: none;` 让滚轮穿透到思考流，结果导致浮层自身的
`overflow-y: auto` 无法收到滚轮和滚动条拖拽事件，长内容无法滚动。

验证目标（机器判定）：
- `.out-body` 规则必须包含 `overflow-y: auto`（或 `overflow: auto` / `overflow: scroll`）。
- `.out-body` 规则及其直属子元素规则不得包含 `pointer-events: none`。
"""
import os
import re

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_VUE = os.path.join(REPO_ROOT, "src", "components", "creative", "Workbench.vue")
BUILT_CSS = os.path.join(REPO_ROOT, "frontend", "dist", "assets", "index-CTLXHR7d.css")


def _extract_style_block(text: str) -> str:
    """提取 <style ...> ... </style> 内容（不区分 scoped / lang）"""
    m = re.search(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    if not m:
        raise AssertionError("Workbench.vue 中未找到 <style> 块")
    return m.group(1)


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _find_rule_blocks(css: str, selector: str) -> list[str]:
    """通过简单大括号匹配查找某选择器对应的规则块（支持后接 pseudo/attribute/scoped marker）。"""
    css = _strip_css_comments(css)
    # 选择器后面可能跟 ` {` 或 `{`（minified）
    pattern = re.compile(re.escape(selector) + r"(?:\[[^\]]+\])?(?:\s*:\s*[^{]+)?\s*\{", re.S)
    blocks = []
    for m in pattern.finditer(css):
        start = m.end() - 1  # 指向 '{'
        depth = 0
        end = start
        for i, ch in enumerate(css[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        blocks.append(css[m.start():end])
    return blocks


@pytest.fixture
def source_css():
    assert os.path.exists(SRC_VUE), f"源码不存在: {SRC_VUE}"
    with open(SRC_VUE, "r", encoding="utf-8") as f:
        return _extract_style_block(f.read())


def _assert_scrollable_block(blocks, ctx):
    """在 .out-body 相关规则中至少有一条包含 overflow-y:auto/scroll（主规则），
    同时没有任何一条包含 pointer-events:none。"""
    assert blocks, f".out-body 规则在 {ctx} 中不存在"
    has_scroll = any(
        re.search(r"overflow(?:-y)?\s*:\s*(?:auto|scroll)", b)
        for b in blocks
    )
    assert has_scroll, f"{ctx} 的 .out-body 规则缺少 overflow-y: auto/scroll"
    for block in blocks:
        assert "pointer-events:none" not in block.replace(" ", ""), \
            f"{ctx} 的 .out-body 规则仍包含 pointer-events:none: {block[:200]}"


def test_out_body_scrollable_and_not_pointer_events_none(source_css):
    """源码 .out-body 主规则自身可滚动，且无任何 .out-body 规则设置 pointer-events:none。"""
    _assert_scrollable_block(_find_rule_blocks(source_css, ".out-body"), "源码")


@pytest.mark.skipif(not os.path.exists(BUILT_CSS), reason="未构建前端，跳过产物检查")
def test_built_css_out_body_scrollable():
    """已构建产物中 .out-body 规则同样保持可滚动、无 pointer-events:none。"""
    with open(BUILT_CSS, "r", encoding="utf-8", errors="replace") as f:
        css = f.read()
    _assert_scrollable_block(_find_rule_blocks(css, ".out-body"), "构建产物")
