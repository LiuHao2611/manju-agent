# -*- coding: utf-8 -*-
"""九域分析后端单测：prompt 构造 / 结果规范化 / 成功路径解析 / 失败路径显式抛错。

2026-09-17 新增（P1 扩写剧本「九域分析」）。
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ai_local  # noqa: E402

SAMPLE_DS = {
    "setting": {
        "tone": "悬疑", "theme": "复仇", "conflict": "真相与代价",
        "characters": [{"name": "周岩", "role": "主角", "desc": "永安中学学生，额角有疤"}],
        "scenes": [{"name": "教学楼", "desc": "雨夜"}],
    },
    "scenes": [
        {"title": "初见", "location": "操场", "characters": ["周岩", "程晴"],
         "beat": "冲突爆发", "summary": "周岩发现程晴的秘密"},
    ],
}


def test_nine_domains_definitions_complete():
    assert len(ai_local._NINE_DOMAINS) == 9
    keys = [d["key"] for d in ai_local._NINE_DOMAINS]
    assert keys == ["world", "character", "relation", "conflict",
                    "hook", "pacing", "emotion", "theme", "commercial"]
    assert all(d["name"] and d["icon"] and d["focus"] for d in ai_local._NINE_DOMAINS)


def test_nine_domains_prompt_contains_script_and_domains():
    prompt = ai_local._nine_domains_prompt(ai_local._nine_domains_input(SAMPLE_DS))
    assert "九域" in prompt
    assert "世界观" in prompt and "商业" in prompt
    assert "周岩" in prompt and "初见" in prompt
    assert prompt.count("【") >= 4


def test_normalize_fills_missing_and_drops_bogus():
    items = [
        {"key": "world", "name": "世界观", "icon": "🌍", "score": 8.8,
         "summary": "设定自洽", "detail": "细节丰富", "advice": "补全规则"},
        {"key": "character", "score": 3.5, "summary": "人物立体"},  # 缺 name/icon/detail
        {"key": "hook", "score": 12.6},  # 超上限 clamp 到 10
        {"key": "bogus", "score": 9.9},  # 非法 key 丢弃
    ]
    out = ai_local._normalize_nine_domains(items)
    assert len(out) == 9
    assert [d["key"] for d in out] == ["world", "character", "relation", "conflict",
                                       "hook", "pacing", "emotion", "theme", "commercial"]
    assert out[0]["score"] == 8.8
    assert out[1]["name"] == "人物" and out[1]["icon"] == "🎭"
    assert out[1]["score"] == 3.5
    assert out[2]["summary"] == "（模型未返回该域分析）"
    # hook 12.6 被 clamp 到 10.0（0-10 制上限）
    assert out[4]["score"] == 10.0
    assert all(0 <= d["score"] <= 10 for d in out)


def test_analyze_success_path_parses_domains(monkeypatch):
    model_json = json.dumps({"domains": [
        {"key": "world", "name": "世界观", "icon": "🌍", "score": 4.0,
         "summary": "设定完整", "detail": "雨夜校园规则自洽", "advice": "补充世界观规则"},
    ] * 9}, ensure_ascii=False)
    calls = {"n": 0}

    def _fake_chat(prompt_, purpose=None, model=None, base_url=None, think=False, llm_ctx=None):
        calls["n"] += 1
        return "```json\n" + model_json + "\n```"

    monkeypatch.setattr(ai_local, "ollama_chat", _fake_chat)
    res = ai_local.analyze_nine_domains(
        SAMPLE_DS, model_config={"provider": "local", "model": "mock"})
    assert calls["n"] == 1
    assert len(res["domains"]) == 9
    assert all(d["name"] for d in res["domains"])
    assert res["meta"]["model"] == "mock"


def test_analyze_failure_raises_on_bad_output(monkeypatch):
    def _bad_chat(*a, **k):
        return "这不是 JSON"

    monkeypatch.setattr(ai_local, "ollama_chat", _bad_chat)
    try:
        ai_local.analyze_nine_domains(
            SAMPLE_DS, model_config={"provider": "local", "model": "mock"})
        raise AssertionError("should have raised ModelUnavailableError")
    except ai_local.ModelUnavailableError as e:
        assert "九域分析失败" in str(e)


def test_analyze_raises_without_detailed_story():
    try:
        ai_local.analyze_nine_domains(None, model_config={"provider": "local", "model": "m"})
        raise AssertionError("should have raised")
    except ai_local.ModelUnavailableError as e:
        assert "扩写" in str(e)

def test_expand_prompt_includes_revision_hints():
    hints = [
        {"key": "character", "name": "人物", "advice": "主角成长弧不够清晰"},
        {"key": "hook", "name": "钩子", "advice": "每场结尾加强悬念"},
    ]
    p = ai_local._expand_story_prompt("周岩：「你来了」", revision_hints=hints)
    assert "九域优化要求" in p
    assert "主角成长弧不够清晰" in p
    assert "每场结尾加强悬念" in p
    assert "不得因优化打乱剧情顺序" in p

def test_expand_prompt_without_hints_unchanged():
    p0 = ai_local._expand_story_prompt("周岩：「你来了」")
    assert "九域优化要求" not in p0

def test_expand_prompt_has_nine_domain_baseline():
    """扩写提示词必须预置九域质量基线：世界观/人物/关系/冲突/钩子/节奏/情绪/主题/商业，
    否则每次扩写完九域分析都不合格、反复重扩写（2026-09-17 用户反馈）。"""
    p = ai_local._expand_story_prompt("周岩：「你来了」")
    assert "九域质量基线" in p
    for kw in ("世界观", "人物", "关系", "冲突", "钩子", "节奏", "情绪", "主题", "商业"):
        assert kw in p, "九域基线缺: %s" % kw
    assert "world_rules" in p and "relationships" in p
    # 无 revision_hints 时九域基线也必须存在（不合格根因：扩写时根本不知道九域会查什么）
    assert "九域优化要求" not in p

def test_expand_story_meta_reports_revision_hints(monkeypatch):
    ok_json = json.dumps({
        "setting": {
            "tone": "悬疑", "theme": "复仇", "conflict": "真相", "art_style": "电影感",
            "color_palette": "冷蓝", "render_spec": "电影级LUT",
            "characters": [{"name": "周岩", "gender": "男", "age": "18",
              "appearance": "清瘦", "clothing": "校服", "personality": "隐忍",
              "desc": "永安中学学生", "identity_card_draft": {
                "outfit": "校服", "hairstyle": "短发", "body_type": "清瘦"},
              "visual_anchors": "额角伤疤、深蓝校服"}],
            "scenes": [{"name": "教学楼", "location": "走廊",
              "time": "雨夜", "description": "特写推镜冷调侧光，周岩握紧拳走进教室，情绪压抑，转场切下一场"}]
        },
        "scenes": [{"index": 1, "title": "初见", "location": "操场",
          "time": "黄昏", "weather": "晴", "characters": ["周岩"],
          "description": "全景摇镜暖橙光，周岩从看台走下，程晴迎面而来，两人对视瞬间紧张氛围骤起，情绪张力拉满，转场至雨夜走廊",
          "dialogue": "周岩：「你来了」", "summary": "两人初见对峙",
          "beat": "悬念", "visual_refs": ["额角伤疤"]}]
    }, ensure_ascii=False)
    seen = {"prompt": None}

    def _fake(prompt_, purpose=None, model=None, base_url=None, think=False, llm_ctx=None):
        seen["prompt"] = prompt_
        return "```json\n" + ok_json + "\n```"

    monkeypatch.setattr(ai_local, "ollama_chat", _fake)
    hints = [{"key": "character", "name": "人物", "advice": "主角成长弧不够清晰"}]
    res = ai_local.expand_story(
        "周岩：「你来了」", model_config={"provider": "local", "model": "mock"},
        revision_hints=hints)
    assert res["meta"]["revision_hints_used"] == 1
    assert "主角成长弧不够清晰" in seen["prompt"]
    assert "九域优化要求" in seen["prompt"]
    assert len(res["detailed_story"]["scenes"]) == 1

def test_expand_story_meta_zero_without_hints(monkeypatch):
    ok_json = json.dumps({
        "setting": {"characters": [{"name": "周岩"}],
          "scenes": [{"name": "教学楼", "location": "走廊", "time": "夜",
            "description": "特写推镜冷调侧光，周岩走进教室，情绪压抑"}]},
        "scenes": [{"index": 1, "title": "初见", "location": "操场",
          "time": "黄昏", "weather": "晴", "characters": ["周岩"],
          "description": "全景摇镜暖橙光，周岩从看台走下，程晴迎面而来，两人对视瞬间紧张氛围骤起，情绪张力拉满，转场至雨夜走廊",
          "dialogue": "周岩：「你来了」", "summary": "两人初见对峙",
          "beat": "悬念", "visual_refs": ["额角伤疤"]}]
    }, ensure_ascii=False)

    def _fake(*a, **k):
        return "```json\n" + ok_json + "\n```"

    monkeypatch.setattr(ai_local, "ollama_chat", _fake)
    res = ai_local.expand_story(
        "周岩：「你来了」", model_config={"provider": "local", "model": "mock"})
    assert res["meta"]["revision_hints_used"] == 0
    assert res["detailed_story"]["setting"]["characters"][0]["name"] == "周岩"
