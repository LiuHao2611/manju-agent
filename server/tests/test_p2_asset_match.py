#!/usr/bin/env python3
"""P2·4.3 资产匹配引擎 · 四层匹配 + 胶囊替换 离线单测（设计文档 §4.3/§4.4）。

覆盖四种匹配场景各建单测（精确/别名/描述/消歧）+ 降级保留原文 + 胶囊替换。
纯逻辑、确定性、不依赖 LLM/ComfyUI，断言 + 非零退出码（机器判定铁律 §0.3）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

from asset_match import (
    match_entity, replace_with_capsules, layer1_exact, layer2_alias,
    layer3_semantic, layer4_context, MatchResult,
)

# 资产库（模拟某项目的角色/场景/道具）
ASSETS = [
    {"asset_id": "r1", "name": "周岩", "type": "role", "role_type": "protagonist",
     "outfit": "蓝白校服", "hairstyle": "短发", "body_type": "偏瘦高个",
     "description": "高二男生，眼神疲惫但执着"},
    {"asset_id": "r2", "name": "程晴", "type": "role", "role_type": "protagonist",
     "outfit": "校服胸口暗红", "hairstyle": "及肩发", "body_type": "娇小",
     "description": "高一女生，气质安静"},
    {"asset_id": "s1", "name": "永安中学操场", "type": "scene", "role_type": None,
     "outfit": "", "hairstyle": "", "body_type": "", "description": "红土跑道，蓝白校服群像"},
    {"asset_id": "p1", "name": "北极星牌闹钟", "type": "prop", "role_type": None,
     "outfit": "", "hairstyle": "", "body_type": "", "description": "90年代国产名牌闹钟"},
]


class Layer1ExactTest(unittest.TestCase):
    def test_exact_name_bind(self):
        m = match_entity("周岩", ASSETS)
        self.assertTrue(m.matched)
        self.assertEqual(m.match_level, "exact_name")
        self.assertEqual(m.action, "bind")
        self.assertEqual(m.asset_id, "r1")
        self.assertEqual(m.confidence, 1.0)

    def test_asset_type_populated_for_frontend_refs(self):
        # 前端重建 shot.refs 依赖 asset_type（role/scene/prop），缺失会退化为默认 role，
        # 导致 P3 引用注入与胶囊类型错误。此处分别断言三类资产的 asset_type 正确落库。
        self.assertEqual(match_entity("周岩", ASSETS).asset_type, "role")
        self.assertEqual(match_entity("程晴", ASSETS).asset_type, "role")
        self.assertEqual(match_entity("永安中学操场", ASSETS).asset_type, "scene")
        self.assertEqual(match_entity("北极星牌闹钟", ASSETS).asset_type, "prop")

    def test_no_match_returns_skip(self):
        m = match_entity("咖啡店老板", ASSETS)
        self.assertFalse(m.matched)
        self.assertEqual(m.action, "skip")


class Layer2AliasTest(unittest.TestCase):
    def test_alias_map_resolves_nickname(self):
        # 「小周」是「周岩」的昵称
        m = match_entity("小周", ASSETS, alias_map={"小周": "周岩"})
        self.assertTrue(m.matched)
        self.assertEqual(m.match_level, "alias")
        self.assertEqual(m.action, "bind")
        self.assertEqual(m.asset_id, "r1")

    def test_edit_distance_leq2(self):
        # 「周严」与「周岩」编辑距离 1 → 别名命中
        m = match_entity("周严", ASSETS)
        self.assertTrue(m.matched)
        self.assertEqual(m.match_level, "alias")
        self.assertEqual(m.asset_id, "r1")


class Layer3SemanticTest(unittest.TestCase):
    def test_descriptive_phrase_matches_identity_card(self):
        # 描述性指代「穿蓝白校服的男生」命中周岩身份卡 outfit=蓝白校服
        m = match_entity("穿蓝白校服的男生", ASSETS)
        self.assertTrue(m.matched)
        self.assertEqual(m.match_level, "semantic")
        # 描述性指代需用户确认 → action=suggest（不硬替换）
        self.assertEqual(m.action, "suggest")
        self.assertEqual(m.asset_id, "r1")

    def test_semantic_no_overlap_returns_skip(self):
        m = match_entity("戴墨镜的神秘女子", ASSETS)
        self.assertFalse(m.matched)
        self.assertEqual(m.action, "skip")


class Layer4ContextTest(unittest.TestCase):
    def test_context_disambiguation_by_role(self):
        # 两个同名「王老师」，靠上下文「数学」消歧到数学老师
        candidates = [
            {"asset_id": "t_math", "name": "王老师", "role_type": "protagonist",
             "description": "数学老师，严肃", "outfit": "", "hairstyle": "", "body_type": ""},
            {"asset_id": "t_pe", "name": "王老师", "role_type": "supporting",
             "description": "体育老师，开朗", "outfit": "", "hairstyle": "", "body_type": ""},
        ]
        chosen = layer4_context("王老师", candidates, context="数学课上王老师布置作业")
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["asset_id"], "t_math")

    def test_context_single_candidate(self):
        cands = [{"asset_id": "x", "name": "王老师", "role_type": "protagonist",
                  "description": "语文老师", "outfit": "", "hairstyle": "", "body_type": ""}]
        chosen = layer4_context("王老师", cands, context="")
        self.assertEqual(chosen["asset_id"], "x")


class CapsuleReplaceTest(unittest.TestCase):
    def test_exact_bind_replaced_with_capsule(self):
        text = "周岩走进永安中学操场，程晴在等他"
        matches = [
            MatchResult(entity="周岩", matched=True, asset_id="r1", asset_name="周岩", match_level="exact_name", action="bind"),
            MatchResult(entity="永安中学操场", matched=True, asset_id="s1", asset_name="永安中学操场", match_level="exact_name", action="bind"),
            MatchResult(entity="程晴", matched=True, asset_id="r2", asset_name="程晴", match_level="exact_name", action="bind"),
        ]
        out = replace_with_capsules(text, matches)
        self.assertIn("@[周岩]", out)
        self.assertIn("@[永安中学操场]", out)
        self.assertIn("@[程晴]", out)
        self.assertNotIn("周岩走进", out)  # 已被替换

    def test_alias_entity_replaced_with_asset_name_capsule(self):
        # 别名命中时 entity（「小周」）≠ asset_name（「周岩」），
        # 必须按 entity 在原文中定位替换，才能产出「文字+资产胶囊」组合（否则仍为纯文本）。
        text = "小周走进教室，程晴在等他"
        matches = [MatchResult(entity="小周", matched=True, asset_id="r1",
                               asset_name="周岩", match_level="alias", action="bind")]
        out = replace_with_capsules(text, matches)
        self.assertIn("@[周岩]", out)          # 别名实体被替换为资产胶囊
        self.assertNotIn("小周走进", out)       # 原文别名已被替换
        self.assertIn("程晴", out)             # 未匹配项保留原文

    def test_suggest_not_replaced_keeps_original(self):
        text = "穿蓝白校服的男生出现了"
        matches = [MatchResult(entity="穿蓝白校服的男生", matched=True, asset_id="r1",
                               asset_name="周岩", match_level="semantic", action="suggest")]
        out = replace_with_capsules(text, matches)
        # action=suggest → 不硬替换，保留原文
        self.assertEqual(out, text)
        self.assertNotIn("@[周岩]", out)

    def test_skip_unmatched_preserved(self):
        text = "咖啡店老板递过来北极星牌闹钟"
        matches = [
            MatchResult(entity="咖啡店老板", matched=False, action="skip"),
            MatchResult(entity="北极星牌闹钟", matched=True, asset_id="p1",
                        asset_name="北极星牌闹钟", match_level="exact_name", action="bind"),
        ]
        out = replace_with_capsules(text, matches)
        self.assertIn("咖啡店老板", out)          # 未匹配保留原文
        self.assertIn("@[北极星牌闹钟]", out)     # 匹配项替换


if __name__ == "__main__":
    unittest.main()
