# -*- coding: utf-8 -*-
"""修复 bug A：角色按 scope 走不同输出契约（画面提示词 / 剧本 / 分镜）。

覆盖：
  - _output_contract(scope) 按 scope 返回对应契约，未知 scope 回退 image；
  - build_system_prompt(role_id=...) 对 script 角色注入剧本契约、image 角色注入图像契约；
  - _parse_output 按 scope 解析 JSON，未守约时退化为整段文本；
  - _finish 在节点/记录里写入 scope 与正确结构。
不依赖正式库（内存 sqlite + 内置角色种子）。
"""
import os
import sys
import sqlite3

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from creative import roles as R
from creative import agent as A


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return c


def test_output_contract_scope_mapping():
    img = A._output_contract(A.SCOPE_IMAGE)
    assert "不要输出 JSON" in img          # 画面卡：自由作答，不再强制 JSON
    assert "代码块" in img
    assert "scenes" in A._output_contract(A.SCOPE_SCRIPT)
    assert "beats" in A._output_contract(A.SCOPE_SCRIPT)
    assert "shots" in A._output_contract(A.SCOPE_PLAN)
    # 未知 scope 回退 image 契约
    assert "不要输出 JSON" in A._output_contract("unknown")


def test_build_system_prompt_injects_scope_contract():
    c = _conn()
    R.ensure_role_tables(c)
    R.seed_builtin_roles(c)

    painter = A.build_system_prompt(role_id="cr_builtin_painter")
    assert "不要输出 JSON" in painter       # 图像契约（自由作答）
    assert "scenes" not in painter         # 不应含剧本字段

    writer = A.build_system_prompt(role_id="cr_builtin_writer")
    assert "scenes" in writer               # 剧本契约
    assert "beats" in writer
    assert "不要输出 JSON" not in writer    # 不应强制图像契约


def test_parse_output_script():
    out = A._parse_output(
        '{"logline":"夏日小镇日常","scenes":[{"no":1,"location":"海边长椅",'
        '"time":"午后","characters":["小舟澪"],"action":"吹风发呆","dialogue":""}],'
        '"characters":[{"name":"小舟澪","motivation":"找回平静"}]}',
        A.SCOPE_SCRIPT, [], [],
    )
    assert out["logline"] == "夏日小镇日常"
    assert out["scenes"][0]["location"] == "海边长椅"
    assert out["characters"][0]["name"] == "小舟澪"
    assert "scope" not in out  # scope 由 _finish 补


def test_parse_output_script_fallback_on_prose():
    out = A._parse_output("这是一段散文，没有 JSON 结构", A.SCOPE_SCRIPT, [], [])
    assert out["logline"] == "这是一段散文，没有 JSON 结构"
    assert out["scenes"] == []


def test_parse_output_plan():
    out = A._parse_output(
        '{"logline":"追逐","shots":[{"no":1,"shot_type":"全景","camera":"跟拍",'
        '"angle":"平视","action":"主角奔跑","dialogue":""}]}',
        A.SCOPE_PLAN, [], [],
    )
    assert out["logline"] == "追逐"
    assert out["shots"][0]["shot_type"] == "全景"


def test_parse_output_image():
    out = A._parse_output(
        '{"prompt_zh":"蓝色少女","prompt_en":"blue girl","negative":"lowres",'
        '"variants":["v2"]}',
        A.SCOPE_IMAGE, [], [],
    )
    assert out["prompt_zh"] == "蓝色少女"
    assert out["prompt_en"] == "blue girl"
    assert out["negative"] == "lowres"
    assert out["variants"] == ["v2"]


def test_finish_writes_scope_and_title():
    c = _conn()
    R.ensure_role_tables(c)
    from creative import sessions as S
    S.ensure_session_tables(c)
    sid = "cs_test_scope"
    c.execute(
        "INSERT INTO creative_sessions(session_id,title,status,round_no) "
        "VALUES (?,?,?,?)", (sid, "t", "草稿", 0),
    )
    c.execute("UPDATE creative_sessions SET role_id=? WHERE session_id=?", ("cr_builtin_writer", sid))
    trace = "tr"

    class _ST:
        @staticmethod
        def publish_node_update(*a, **k):
            pass
        @staticmethod
        def publish_record_append(*a, **k):
            pass

    out = A._finish(c, sid, '{"logline":"梗","scenes":[{"no":1}]}',
                    {"in_tokens": 1, "out_tokens": 2, "cache_hit_tokens": 0},
                    10, 1, [], [], 3, S, _ST, trace, scope=A.SCOPE_SCRIPT)
    assert out["scope"] == A.SCOPE_SCRIPT
    node = S.list_nodes(c, sid)[-1]
    assert node["title"] == "剧本结构"
    snap = node["content_snapshot"]
    assert snap["logline"] == "梗"


def test_extract_json_repair_truncated_markdown():
    """截断的 markdown-wrapped JSON 也能被修复并解析出字段。"""
    raw = '```json\n{"logline":"夏日海岛","beats":[{"name":"起","content":"开端"}],"scenes":[{"no":1,"location":"海边","time":"午后","characters":["小舟澪"],"action":"未完待续'
    obj = A._extract_json(raw)
    assert obj is not None and isinstance(obj, dict)
    assert obj.get("logline") == "夏日海岛"
    assert obj.get("beats") == [{"name": "起", "content": "开端"}]
    assert len(obj.get("scenes", [])) == 1
    # 截断处字符串被补齐，至少能保留有效字段
    assert obj["scenes"][0].get("location") == "海边"


def test_extract_json_tolerates_noise_around_fence():
    """JSON 前后有说明文字也能正确提取。"""
    raw = '好的，这是结果：\n```json\n{"logline":"追逐","shots":[{"no":1,"shot_type":"全景"}]}\n```\n希望对你有帮助。'
    obj = A._extract_json(raw)
    assert obj is not None
    assert obj.get("logline") == "追逐"
    assert obj["shots"][0]["shot_type"] == "全景"


def test_parse_output_script_truncated_json():
    """剧本输出被 max_tokens 截断时仍应解析为结构化对象，而非把 raw JSON 塞进 logline。"""
    raw = '```json\n{"logline":"夏日海岛","beats":[{"name":"起","content":"开端"}],"scenes":[{"no":1,"location":"海边","time":"午后","characters":["小舟澪"],"action":"未完待续'
    out = A._parse_output(raw, A.SCOPE_SCRIPT, [], [])
    assert out["logline"] == "夏日海岛"
    assert len(out["scenes"]) == 1
    # 修复后不应把整段 raw markdown JSON 塞进 logline
    assert "```json" not in out["logline"]
    assert "夏日海岛" in out["logline"] and len(out["logline"]) < 100
