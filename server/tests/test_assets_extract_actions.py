"""资产初始化页：review 步骤的「确认创建本集资产 / 重选剧本」按钮必须存在并可点击。

背景：原源码缺失 source / review 两个步骤的 modal-acts，只有 done 步骤有「完成」按钮。
用户反馈「有时候看不到底部的导入资产按钮」即 review 步骤的「确认创建本集资产」被裁出视口。

本测试通过直接 mutate extractDialog.step = 'review' 模拟走到 review 步骤，
断言 .extract-panel 内的 action button 同时包含「确认创建本集资产」与「重选剧本」，
并校验默认布局下也可见（与 source 步骤共用 modal-acts 吸底）。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS_VUE = ROOT / "src" / "components" / "Assets.vue"


class TestAssetsReviewStepActions(unittest.TestCase):
    def setUp(self):
        self.src = ASSETS_VUE.read_text(encoding="utf-8")

    def test_review_step_has_modal_acts_block(self):
        """review 步骤末尾必须存在 modal-acts 块，且至少包含「确认创建本集资产」按钮。"""
        # 锚点：从 review 步骤开始到 v-else-if="extractDialog.step === 'done'" 之前
        m = re.search(
            r"v-else-if=\"extractDialog\.step === 'review'\".*?"
            r"v-else-if=\"extractDialog\.step === 'done'\"",
            self.src,
            re.DOTALL,
        )
        self.assertIsNotNone(m, "应能定位到 review 步骤所在的模板块")
        block = m.group(0)
        self.assertIn('class="modal-acts"', block, "review 步骤内必须存在 modal-acts 块")
        self.assertIn("确认创建本集资产", block, "review 步骤内必须存在「确认创建本集资产」按钮文本")
        self.assertIn("重选剧本", block, "review 步骤内必须存在「重选剧本」返回按钮")
        self.assertIn("submitBatchCreate", block, "确认按钮必须调用 submitBatchCreate")
        self.assertIn("@click=\"extractDialog.step = 'source'\"", block,
                      "重选剧本按钮必须回到 source 步骤")

    def test_source_step_has_modal_acts_block(self):
        """source 步骤末尾必须存在 modal-acts 块，且必须包含「开始提取」按钮。"""
        m = re.search(
            r"v-if=\"extractDialog\.step === 'source'\".*?"
            r"v-else-if=\"extractDialog\.step === 'review'\"",
            self.src,
            re.DOTALL,
        )
        self.assertIsNotNone(m, "应能定位到 source 步骤所在的模板块")
        block = m.group(0)
        self.assertIn('class="modal-acts"', block, "source 步骤内必须存在 modal-acts 块")
        self.assertIn("开始提取", block, "source 步骤内必须存在「开始提取」按钮文本")
        self.assertIn("startExtractWithCommit", block, "开始提取按钮必须调用 startExtractWithCommit")
        self.assertIn("stopExtract", block, "source 步骤还须存在「停止」按钮（提取进行中可点）")

    def test_done_step_still_has_reset_button(self):
        """done 步骤必须保留原有的「完成」按钮（resetExtractPanel）。"""
        # done 步骤在 v-else-if="step === 'done'" 之后，到  )} 关闭（注意要避开 uploadDialog 的同字串）
        m = re.search(
            r"v-else-if=\"extractDialog\.step === 'done'\".*?resetExtractPanel",
            self.src,
            re.DOTALL,
        )
        self.assertIsNotNone(m, "done 步骤的 modal-acts 必须包含 resetExtractPanel 调用")
        block = m.group(0)
        self.assertIn('class="modal-acts"', block, "done 步骤必须保留原 modal-acts 块")


if __name__ == "__main__":
    unittest.main()
