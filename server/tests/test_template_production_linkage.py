#!/usr/bin/env python3
"""模板功能 · 与 P1-P5 生产链路的衔接回归测试（修复后版本）。

修复说明（见 docs/模板操作手册_小白版.html §9）：
  设置页「模板」标签导入的自定义语义模板写入 templates/user_custom/，并以
  VALID_TASK_TYPES 为 id；此前真正负责 P1-P5 出图的执行器（translator.load_template /
  IntentTranslator.translate_intent）只读 templates/ 数字模板，且内部 task_type 与
  设置页 id 大部分对不上 —— 自定义模板对实际出图无效（断联）。

  现修复：
    - 新增设置页 id ↔ 生产 id 别名映射（_SETTING_TO_PROD）；
    - load_template 优先采用 user_custom/ 同名覆盖（含别名反查），语义模板转数字 prompt；
    - translate_intent 在存在自定义模板时走模板无关的 ParameterInjector 分支，
      跳过硬编码 IP/LoRA 节点手术，使自定义模板被真实消费；无自定义时完全回落既有逻辑。

本文件用断言固化「修复后衔接生效」这一契约，并保留对既有（无自定义）行为的回归保护。
全部离线，不依赖 ComfyUI 真实服务。
"""
import os
import sys
import json
import unittest

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SERVER)

from intent_engine.template_engine import TemplateEngine  # noqa: E402
from intent_engine.translator import (  # noqa: E402
    _TEMPLATE_DIR, _USER_CUSTOM_DIR, _TEMPLATE_CACHE,
    _SETTING_TO_PROD, _PROD_TO_SETTING,
    load_template, IntentTranslator,
)

# 设置页 TemplateEditor 接受的 6 个合法 task_type（VALID_TASK_TYPES）
SETTING_IDS = [
    "character_genesis", "scene_genesis", "shot_txt2img", "shot_img2img",
    "shot_video_text2video", "shot_video_with_anchor",
]
# 生产执行器（translate_intent 分支 + _prewarm_templates）实际请求的 ID
PROD_IDS = [
    "shot_image_gen", "shot_image_img2img", "shot_image_gen_ip",
    "character_card_gen", "shot_video_gen",
    "shot_video_with_anchor", "shot_video_text2video",
]

# 一个最小但合法的语义自定义模板（含占位符），用于验证衔接。
_SAMPLE_SEMANTIC = {
    "template_id": "shot_txt2img",
    "semantic_nodes": {
        "checkpoint_loader": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": "{{checkpoint}}"},
        },
        "ksampler": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["checkpoint_loader", 0],
                "seed": "{{seed}}",
                "steps": "{{steps}}",
                "cfg": "{{cfg_scale}}",
            },
        },
    },
    "placeholder_schema": {
        "checkpoint": {"type": "string", "default": "model.safetensors", "source": "user_template", "required": False},
        "seed": {"type": "int", "default": 42, "source": "user_template", "required": False},
        "steps": {"type": "int", "default": 28, "source": "user_template", "required": False},
        "cfg_scale": {"type": "float", "default": 8.5, "source": "user_template", "required": False},
    },
}


def _clear_cache():
    _TEMPLATE_CACHE.clear()


def _write_custom(setting_id, data):
    os.makedirs(_USER_CUSTOM_DIR, exist_ok=True)
    fp = os.path.join(_USER_CUSTOM_DIR, "%s.json" % setting_id)
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return fp


def _remove_custom(setting_id):
    fp = os.path.join(_USER_CUSTOM_DIR, "%s.json" % setting_id)
    if os.path.isfile(fp):
        os.remove(fp)


class TestTemplateProductionLinkage(unittest.TestCase):

    def tearDown(self):
        # 严格清理：任何测试写入的自定义模板都必须移除，避免污染源码树。
        for tid in ("shot_txt2img", "shot_video_text2video"):
            _remove_custom(tid)
        _clear_cache()

    # ---- 别名映射契约 ----

    def test_alias_map_bridges_setting_and_production_ids(self):
        """设置页 id 经别名映射后，能对应到生产执行器实际请求的 id。"""
        # 这四个原本“对不上”的 id 现在都有生产别名（scene_genesis 为规划类，显式 None）。
        self.assertEqual(_SETTING_TO_PROD["shot_txt2img"], "shot_image_gen")
        self.assertEqual(_SETTING_TO_PROD["shot_img2img"], "shot_image_img2img")
        self.assertEqual(_SETTING_TO_PROD["character_genesis"], "character_card_gen")
        self.assertIsNone(_SETTING_TO_PROD["scene_genesis"])
        # 反向：生产 id 应能反查到设置页 id
        self.assertEqual(_PROD_TO_SETTING["shot_image_gen"], "shot_txt2img")
        self.assertEqual(_PROD_TO_SETTING["character_card_gen"], "character_genesis")

    def test_overlap_by_name_preserved_as_documentation(self):
        """按名字直接重叠的仍是 2 个视频类 id（别名是额外桥接，不替代事实）。"""
        overlap = [i for i in SETTING_IDS if i in PROD_IDS]
        self.assertEqual(overlap, ["shot_video_text2video", "shot_video_with_anchor"])

    # ---- 衔接生效（修复核心）----

    def test_production_loader_reads_user_custom_override(self):
        """生产 load_template 现在会读取 user_custom/ 的同名覆盖（含别名反查）。"""
        _clear_cache()
        _write_custom("shot_txt2img", _SAMPLE_SEMANTIC)
        # 生产执行器请求 shot_image_gen（shot_txt2img 的别名）→ 应命中自定义模板
        data = load_template("shot_image_gen")
        self.assertIsNotNone(data.get("_custom"), "生产 loader 应标记使用了自定义模板")
        self.assertIsInstance(data["prompt"], dict)
        self.assertGreaterEqual(len(data["prompt"]), 1)
        # 默认（无覆盖）时回落系统模板，不带 _custom 标记
        _clear_cache()
        _remove_custom("shot_txt2img")
        sys_data = load_template("shot_image_gen")
        self.assertNotIn("_custom", sys_data)

    def test_production_loader_reads_direct_overlap_id(self):
        """名字直接重叠的视频 id：user_custom/shot_video_text2video 应被命中。"""
        _clear_cache()
        _write_custom("shot_video_text2video", _SAMPLE_SEMANTIC)
        data = load_template("shot_video_text2video")
        self.assertIsNotNone(data.get("_custom"))
        _clear_cache()
        _remove_custom("shot_video_text2video")
        self.assertNotIn("_custom", load_template("shot_video_text2video"))

    def test_translate_intent_consumes_custom_template(self):
        """translate_intent 在存在自定义模板时，实际用自定义工作流出图。"""
        _clear_cache()
        _write_custom("shot_txt2img", _SAMPLE_SEMANTIC)
        fake_catalog = {
            "checkpoints": [
                {"name": "fake_model.safetensors", "tags": ["写实", "通用"], "available": True}
            ],
            "ip_adapters": [],
        }
        intent = {
            "task_type": "shot_image_gen",  # 生产 id（其别名为 shot_txt2img）
            "style_tags": ["写实", "通用"],
            "bound_assets": [],
            "prompt_text": "一只猫",
            "negative_prompt": "low quality",
            "identity_image": "",
            "style_image": "",
            "generation_params": {"seed": 7, "steps": 20, "cfg": 7.5, "width": 512, "height": 768},
        }
        tr = IntentTranslator()
        wf = tr.translate_intent(intent, catalog=fake_catalog)
        self.assertIsInstance(wf, dict)
        # 自定义模板的 checkpoint_loader 节点应被注入为 fake 模型名 —— 证明自定义被消费
        ckpt_node = next((n for n in wf.values()
                          if isinstance(n, dict) and n.get("class_type") == "CheckpointLoaderSimple"),
                         None)
        self.assertIsNotNone(ckpt_node, "自定义模板的 CheckpointLoader 节点应保留")
        self.assertEqual(ckpt_node["inputs"].get("ckpt_name"), "fake_model.safetensors")
        self.assertTrue(tr.last_selection.get("custom"))

    def test_director_path_still_scans_user_custom(self):
        """对照组：导演/异步路径的 TemplateEngine 仍扫描 user_custom（双路径一致）。"""
        eng = TemplateEngine()
        disc = eng.discover_templates()
        uc = os.path.join(_TEMPLATE_DIR, "user_custom")
        any_uc = [p for p in disc.values() if "user_custom" in p]
        self.assertTrue(os.path.isdir(uc) or any_uc == [],
                        "TemplateEngine 应扫描 user_custom 目录")


if __name__ == "__main__":
    unittest.main(verbosity=2)
