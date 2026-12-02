# -*- coding: utf-8 -*-
"""「自由对话 + 画面卡派生提取」回归（test_creative_free_chat_prompt_card.py）。

验证 2026-09-16 解耦改造：
  - 画面契约不再强制模型输出 JSON，改为「自由作答 + ``` 代码块」软约定；
  - _extract_prompt_groups 能从自由文本里确定性提取多组提示词（含中文对照/负面词）；
  - _parse_output(image) 对自由文本走提取、对旧 JSON 保持向后兼容；
  - _filter_used_tags 仍只保留真出现在提示词里的词条。
纯函数 + 内存校验，不依赖正式库与在线模型。
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from creative import agent as A

SAMPLE = "\n".join([
    "按「主体+尺度参照+风格+光线氛围+构图+质量词」公式，为你组装四组巨物提示词。",
    "",
    "① 生物·山脉级泰坦龙兽",
    "英文提示词",
    "```",
    "A gargantuan primordial beast, a mountain-sized titan dragon with obsidian-black armored scales",
    "```",
    "中文对照：一只巨硕的远古巨兽，山脉般大小的泰坦龙。",
    "",
    "② 城市·淹没都市巨兽",
    "英文提示词",
    "```",
    "A mountain-sized colossal beast wading through a flooded megacity at dawn",
    "```",
    "中文对照：一头山脉般大小的巨兽于黎明时分涉水穿过被淹没的巨型都市。",
    "",
    "负向提示词",
    "```",
    "low quality, jpeg artifacts, blurry",
    "```",
    "使用建议：想要变体可优先替换光线词。",
])


def test_image_contract_is_free_chat_not_forced_json():
    c = A._output_contract(A.SCOPE_IMAGE)
    assert "不要输出 JSON" in c, "契约应明确不再强制 JSON"
    assert "代码块" in c, "契约应给出 ``` 代码块软约定，方便提取"


def test_extract_groups_from_free_text():
    groups = A._extract_prompt_groups(SAMPLE)
    assert len(groups) == 2, f"应提取 2 组，实际 {len(groups)}"
    assert groups[0]["title"] == "① 生物·山脉级泰坦龙兽"
    assert groups[0]["en"].startswith("A gargantuan")
    assert "远古巨兽" in groups[0]["zh"]
    assert groups[0]["negative"] == "low quality, jpeg artifacts, blurry"
    assert groups[1]["title"] == "② 城市·淹没都市巨兽"
    assert "megacity" in groups[1]["en"]
    assert "巨兽" in groups[1]["zh"]


def test_extract_groups_none_when_no_fence():
    assert A._extract_prompt_groups("就只有一段散文，没有任何代码块。") == []


def test_parse_output_free_text_builds_groups():
    res = A._parse_output(SAMPLE, A.SCOPE_IMAGE, [], [])
    assert len(res["groups"]) == 2
    assert res["prompt_en"].startswith("A gargantuan")
    assert "山脉般大小" in res["prompt_zh"]
    assert res["variants"] == ["A mountain-sized colossal beast wading through a flooded megacity at dawn"]
    assert "泰坦龙兽" in res["answer"], "answer 应是模型完整自由回答"
    assert res["negative"] == "low quality, jpeg artifacts, blurry"


def test_parse_output_backward_compat_json():
    js = json.dumps({
        "prompt_zh": "中文画面", "prompt_en": "english prompt",
        "negative": "blurry", "variants": ["variant one"],
    }, ensure_ascii=False)
    res = A._parse_output(js, A.SCOPE_IMAGE, [], [])
    assert res["prompt_en"] == "english prompt"
    assert res["negative"] == "blurry"
    assert len(res["groups"]) == 2  # 主图 + 1 个变体
    assert res["variants"] == ["variant one"]


def test_parse_output_degrade_when_no_fence():
    res = A._parse_output("模型没按约定包代码块，就一段话。", A.SCOPE_IMAGE, [], [])
    assert res["groups"] == []
    assert res["prompt_zh"] == "模型没按约定包代码块，就一段话。"
    assert res["answer"] == "模型没按约定包代码块，就一段话。"


def test_filter_used_tags_keeps_only_used():
    used = [
        {"zh": "史诗感", "en": "epic feeling"},
        {"zh": "电影感", "en": "cinematic"},
        {"zh": "物件悬浮", "en": "floating objects"},
        {"zh": "电影院", "en": "cinema"},
    ]
    out = A._filter_used_tags(used, "史诗感与电影感", "epic feeling, cinematic")
    kept = {t["en"] for t in out}
    assert kept == {"epic feeling", "cinematic"}, "cinema 不得因 cinematic 子串误留"


# ---------------- 收尾记录：自由作答的回答必须被看见 ----------------

ANSWER = ("给你四组巨物提示词：\n\n① 生物·山脉级泰坦龙兽\n英文提示词\n```\n"
          "A titan dragon\n```\n中文对照：一只巨兽。")
COT = "The user wants four sets of prompts. I searched the dictionary."


def test_parse_output_tolerates_json_array():
    """模型自由作答里夹带 [...] 时 _extract_json 可能返回 list，绝不能崩（曾 AttributeError）。"""
    res = A._parse_output("先说明构图 [A, B, C] 这几种。", A.SCOPE_IMAGE, [], [])
    assert res["groups"] == []
    assert res["prompt_zh"] == "先说明构图 [A, B, C] 这几种。"


def test_final_record_payload_free_chat_keeps_answer():
    """自由作答收尾轮：回答必须完整进 full_text，绝不能被推理链顶掉（用户看不到回答的根因）。"""
    summary, full = A._final_record_payload(ANSWER, COT, True)
    assert full == ANSWER, "full_text 必须是模型的完整回答"
    assert "The user wants" not in full, "推理链不得顶替回答"
    assert summary and "The user wants" not in summary
    assert "```" not in summary, "摘要里不应出现代码块反引号"


def test_final_record_payload_json_final_not_shown_as_thinking():
    """JSON 收尾轮（剧本/分镜/旧格式）：不把 raw JSON 当思考展示。"""
    js = '{"prompt_zh": "蓝色少女", "prompt_en": "blue girl"}'
    _, full = A._final_record_payload(js, "some reasoning", True)
    assert full == "some reasoning"
    assert "prompt_zh" not in full


def test_final_record_payload_mid_round_prefers_reasoning():
    """中间轮（带 tool_calls）仍优先推理链。"""
    _, full = A._final_record_payload("我先查词。", "I should search the dictionary.", False)
    assert full == "I should search the dictionary."
