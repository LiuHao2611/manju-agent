# -*- coding: utf-8 -*-
"""资产初始化页左侧「从剧本提取资产」面板布局回归测试。

修复背景：原 .extract-panel 自身滚动且内部 flex item 被内容撑开，导致
底部「开始提取」按钮被推到视口外、无法滚动到达。本测试断言构建产物 CSS
已包含关键布局规则：面板固定高度且溢出隐藏、内部内容区独立滚动、底部
操作按钮始终可见。
"""
import glob
import os
import re
import unittest

_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _find_built_css():
    dist = os.path.join(_root, "frontend", "dist", "assets")
    if not os.path.isdir(dist):
        return None
    css = glob.glob(os.path.join(dist, "index-*.css"))
    return css[0] if css else None


def _rule_blocks(css, selector_base):
    """提取以 selector_base 开头的规则块（兼容 Vue scoped CSS 的 [data-v-xxx]）。"""
    pattern = re.compile(
        r"\." + re.escape(selector_base) + r"(?:\[data-v-[a-z0-9]+\])?\{([^}]*)\}"
    )
    return pattern.findall(css)


class TestAssetsExtractPanelLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css_path = _find_built_css()
        if not cls.css_path:
            raise FileNotFoundError("未找到构建后的 CSS 文件，请先运行 build_frontend.sh")
        with open(cls.css_path, "r", encoding="utf-8") as f:
            cls.css = f.read()

    def test_extract_panel_has_fixed_height_and_hidden_overflow(self):
        """左侧面板固定为视口高度（已扣除顶栏 220px）并隐藏外层溢出，避免被内部内容撑开。

        背景：原 calc(100vh - 80px) 漏算 topBar(54) + bookShell paddingTop(46) + pageHead(~105)
        ≈ 220 的实际占据，导致面板底部约 141px 被裁出视口，按钮不可见。
        修复后改为 calc(100vh - 220px)，与 layout 实测一致（dump 显示 panel y=221, h≈579）。
        """
        blocks = _rule_blocks(self.css, "extract-panel")
        self.assertTrue(len(blocks) >= 1, "应存在 .extract-panel 规则")
        joined = "".join(blocks)
        self.assertIn("height:calc(100vh - 220px)", joined)
        self.assertIn("max-height:calc(100vh - 220px)", joined)
        self.assertIn("overflow:hidden", joined)

    def test_extract_panel_inner_is_scrollable(self):
        """内容区 .extract-panel-inner 独立滚动且最小高度为 0。"""
        blocks = _rule_blocks(self.css, "extract-panel-inner")
        self.assertTrue(len(blocks) >= 1, "应存在 .extract-panel-inner 规则")
        joined = "".join(blocks)
        self.assertIn("overflow-y:auto", joined)
        self.assertIn("min-height:0", joined)

    def test_extract_step_uses_flex_column(self):
        """步骤容器使用 flex column，确保按钮可贴在底部。"""
        blocks = _rule_blocks(self.css, "extract-step")
        self.assertTrue(len(blocks) >= 1, "应存在 .extract-step 规则")
        joined = "".join(blocks)
        self.assertIn("display:flex", joined)
        self.assertIn("flex-direction:column", joined)

    def test_modal_acts_is_pinned_to_bottom(self):
        """底部操作按钮通过 margin-top:auto 固定到底部。"""
        pattern = re.compile(
            r"\.extract-step(?:\[data-v-[a-z0-9]+\])?\s*>\s*\.modal-acts(?:\[data-v-[a-z0-9]+\])?\{([^}]*)\}"
        )
        blocks = pattern.findall(self.css)
        self.assertTrue(len(blocks) >= 1, "应存在 .extract-step > .modal-acts 规则")
        self.assertIn("margin-top:auto", "".join(blocks))

    def test_extract_story_height_is_constrained(self):
        """剧本输入区默认高度受限，避免过度占用面板空间。"""
        blocks = _rule_blocks(self.css, "extract-story")
        self.assertTrue(len(blocks) >= 1, "应存在 .extract-story 规则")
        joined = "".join(blocks)
        self.assertIn("min-height:80px", joined)
        self.assertIn("max-height:160px", joined)


if __name__ == "__main__":
    unittest.main()
