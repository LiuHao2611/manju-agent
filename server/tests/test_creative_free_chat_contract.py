# -*- coding: utf-8 -*-
"""创意工坊「自由对话」契约回归（2026-09-17）。

用户诉求：创作工作台要能像聊天一样自由对话；成品卡只负责把模型输出的提示词
单独整理出来，而**不是**强制模型输出固定 JSON。

本测试锁定：
1. image 契约 = 自由对话（不许逼 JSON）；
2. script/plan 契约 = 先自由对话、结尾附结构化代码块（仍含 scenes/beats/shots，
   但不得出现"不要输出 JSON"这句——否则 writer 系统提示词会自相矛盾）；
3. 追问润色模板不再强制 JSON；
4. 工具上限提示不再强制 JSON；
5. 解析侧：模型"散文 + ```json 块"时能取到结构化字段；自由作答整段保留为回答。

注：本文件为**新增**回归，不改动既有只读验收测试
（test_creative_agent_scope.py / test_creative_refine.py 等继续原样通过）。
"""
import io
import os

from creative import agent as A

AGENT_PY = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "creative", "agent.py"
)


def _src():
    with io.open(AGENT_PY, encoding="utf-8") as f:
        return f.read()


def test_image_contract_is_free_chat():
    t = A._output_contract(A.SCOPE_IMAGE)
    assert "不要输出 JSON" in t
    assert "代码块" in t


def test_script_contract_free_chat_with_structured_block():
    t = A._output_contract(A.SCOPE_SCRIPT)
    assert "scenes" in t and "beats" in t          # 既有验收测试要求（勿删）
    assert "不要输出 JSON" not in t                 # writer 系统提示词不得含此句
    assert "自然语言" in t and "```json" in t       # 先自由对话、结尾附结构化块


def test_plan_contract_free_chat_with_structured_block():
    t = A._output_contract(A.SCOPE_PLAN)
    assert "shots" in t
    assert "自然语言" in t and "```json" in t


def test_refine_template_no_longer_forces_json():
    t = A.REFINE_USER_TPL
    assert "重新输出完整 JSON" not in t
    assert "自然语言" in t
    assert "```" in t


def test_tool_limit_message_no_longer_forces_json():
    src = _src()
    assert "请直接输出最终 JSON" not in src
    assert "工具调用已达上限" in src


def test_parse_script_prose_plus_json_block():
    """script 改"散文 + ```json 块"后，_extract_json 仍能取到结构化字段。"""
    text = (
        "先讲一下故事：雨夜的城市里……\n"
        "```json\n"
        '{"logline": "雨夜追逐", "beats": [{"name": "起", "content": "相遇"}],'
        ' "scenes": [{"no": 1, "location": "街口"}]}\n'
        "```\n"
    )
    out = A._parse_output(text, A.SCOPE_SCRIPT, [], [])
    assert out["logline"] == "雨夜追逐"
    assert out["beats"] and out["beats"][0]["name"] == "起"
    assert out["scenes"] and out["scenes"][0]["location"] == "街口"


def test_final_payload_keeps_free_answer_for_script():
    """收尾轮的整段自由作答要被保留（不再只显示 CoT / 只显示 JSON）。"""
    text = '先讲一下故事……\n```json\n{"logline": "X"}\n```'
    summary, full = A._final_record_payload(text, "some reasoning", True)
    assert full == text                 # 回答整段保留
    assert "reasoning" not in summary
    assert "```" not in summary          # 摘要里不出现代码围栏


# ---------------------------------------------------------------------------
# 2026-09-17 真实事故回归：「剧本卡梗概变成 4258 字全文 + 原始 JSON，盖住整个思考流」
# 根因链（全部有客观证据）：
#   ① 模型在 json 字符串里嵌套英文双引号 → json.loads 报 Expecting ',' delimiter
#   ② 整块结构化数据解析失败 → beats/scenes/characters 全空
#   ③ logline 兜底 = final_text.strip() → 前端剧本卡「梗概」= 整篇回答（含原始 JSON）
# ---------------------------------------------------------------------------
BROKEN_BARE_QUOTES = (
    "先讲一下故事，这里是正常人话。\n"
    "```json\n"
    "{\n"
    '  "logline": "老周三天内保住一车熟桃",\n'
    '  "scenes": [\n'
    '    {"no": 1, "location": "果园", "action": "老周蹲下捡桃",'
    ' "dialogue": "收购商（电话）："少一筐，价砍一半。"／老周："少你个头！""}\n'
    "  ],\n"
    '  "characters": [{"name": "老周", "motivation": "保住桃", "trait": "嘴硬"}]\n'
    "}\n"
    "```\n"
)


def test_extract_json_repairs_bare_quotes_in_string():
    """字符串值里的裸英文双引号要被补转义，整块才能解析出来。"""
    parsed = A._extract_json(BROKEN_BARE_QUOTES)
    assert isinstance(parsed, dict), "裸双引号修复后应能解析成 dict"
    assert parsed["logline"] == "老周三天内保住一车熟桃"
    assert parsed["scenes"][0]["location"] == "果园"
    assert parsed["scenes"][0]["dialogue"].count('"') >= 2   # 原始引号保留在值里


def test_extract_json_prefers_fenced_block_over_earlier_brace():
    """正文里先出现 { 也不影响：契约优先抽 ```json 围栏块。"""
    text = '先看这个 {示意} 说明。\n```json\n{"logline": "A", "scenes": []}\n```\n后面还有话。'
    parsed = A._extract_json(text)
    assert isinstance(parsed, dict)
    assert parsed["logline"] == "A"


def test_script_parse_ok_for_broken_bare_quotes():
    """事故原文形状：修好后 logline 正确、分场/人物不再为空。"""
    out = A._parse_output(BROKEN_BARE_QUOTES, A.SCOPE_SCRIPT, [], [])
    assert out["logline"] == "老周三天内保住一车熟桃"
    assert len(out["scenes"]) == 1
    assert out["characters"][0]["name"] == "老周"


def test_script_logline_fallback_is_first_paragraph_not_whole_text():
    """解析彻底失败时，梗概只能是「回答首段」，绝不能是整篇回答/原始 JSON。"""
    text = (
        "词库查完了：桃林、雾、清晨都有现成词条。\n\n"
        "下面把企划完整讲一遍。\n\n"
        "### 一句话梗概\n果园主老周要在三天内保住一车熟桃。\n\n"
        "```json\n{ 这段是坏掉的 json ,,, }\n```\n\n"
        "### 总结\n尾段说明文字。\n"
    )
    out = A._parse_output(text, A.SCOPE_SCRIPT, [], [])
    assert out["logline"].startswith("词库查完了")
    assert len(out["logline"]) <= 200, "梗概不得是整篇回答"
    assert "```" not in out["logline"]
    assert "坏掉的 json" not in out["logline"]
    assert out["scenes"] == [] and out["beats"] == []


def test_plan_logline_fallback_is_first_paragraph_not_whole_text():
    text = "整体节奏先快后慢，镜头以手持为主。\n\n" + "很长的展开说明。" * 60
    out = A._parse_output(text, A.SCOPE_PLAN, [], [])
    assert out["logline"].startswith("整体节奏先快后慢")
    assert len(out["logline"]) <= 200


def test_oversized_model_logline_is_trimmed():
    """模型把整篇回答塞进 logline 字段时，也要被收敛成首段。"""
    huge = {"logline": "一句话梗概。" + "啰嗦展开。" * 200, "scenes": [{"no": 1}]}
    out = A._parse_output(
        "人话开头。\n```json\n" + __import__("json").dumps(huge, ensure_ascii=False) + "\n```",
        A.SCOPE_SCRIPT, [], [],
    )
    assert out["logline"].startswith("一句话梗概。")
    assert len(out["logline"]) <= 200


def test_contract_warns_against_bare_ascii_quotes():
    """源头防呆：script/plan 契约必须明确禁止 JSON 里出现英文双引号。"""
    for sc in (A.SCOPE_SCRIPT, A.SCOPE_PLAN):
        assert "英文双引号" in A._output_contract(sc)
