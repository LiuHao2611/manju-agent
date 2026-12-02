# -*- coding: utf-8 -*-
"""创意工坊·在线模型真实端到端验证（opt-in，会消耗模型额度）。

【为什么要有这个文件】
既有创意工坊测试全部用 monkeypatch 把 `creative.llm.chat` mock 掉，只能证明
"代码路径不抛异常"，**证明不了**"配好模型后真的能产出创意"。本文件用真实
HTTP 打到运行中的后端（默认 127.0.0.1:7788），端到端验证：
    模型连通 → 灵感触发(主题/词条) → AI 润色 → 创作链(工作台全流程)
    → 多轮追问(refine) → 生成历史落库 → token 用量聚合。

【怎么跑】（默认 skip，防止日常回归/CI 烧额度）
    $env:MANJU_ONLINE_E2E = "1"
    .\\server\\.venv\\Scripts\\python.exe -m pytest server/tests/test_creative_online_e2e.py -q

【前置条件】
  1. 后端 7788 已启动（改后端代码必须重启才生效）；
  2. 设置页已配 modelSettings.create.online（apiKey / model / baseUrl）；
  3. 该模型在平台上确实有可用额度。

【视觉类用例】额外门控 MANJU_ONLINE_VISION=1（部分文本模型不支持图片输入）。
"""
import base64
import io
import json
import os
import time

import pytest
import requests

pytestmark = pytest.mark.skipif(
    os.environ.get("MANJU_ONLINE_E2E") != "1",
    reason="需要真实在线模型额度：设 MANJU_ONLINE_E2E=1 开启",
)

BASE = os.environ.get("MANJU_API_BASE", "http://127.0.0.1:7788/api/v1")
TIMEOUT = float(os.environ.get("MANJU_ONLINE_TIMEOUT", "300"))
VISION_ON = os.environ.get("MANJU_ONLINE_VISION") == "1"
# 会话终态（creative.sessions.STATUS_*）：注意与**节点**状态区分 ——
# 会话是「已完成 / 中断」，节点是「完成 / 失败 / 进行中」（曾把两者混用导致
# 误判"300s 未完成"，实际会话 40s 就已完成）。
DONE_STATUS = ("已完成", "中断")

THEME = "雨夜霓虹街头，一位穿旗袍的女子撑伞回眸，电影感"


# ----------------------------------------------------------------------
# HTTP 助手（信封断言：HTTP 200 且 code==0，否则报错带原文便于排障）
# ----------------------------------------------------------------------
def _req(method, path, body=None):
    r = requests.request(method, BASE + path, json=body, timeout=TIMEOUT)
    assert r.status_code == 200, \
        "HTTP %s %s → %s：%s" % (method, path, r.status_code, r.text[:400])
    js = r.json()
    assert js.get("code") == 0, "信封 code != 0（%s %s）：%s" % (
        method, path, json.dumps(js, ensure_ascii=False)[:400])
    return js.get("data") or {}


def _wait_session(sid, timeout=300):
    """轮询会话直到终态（创作/追问都在后台线程跑）。"""
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        data = _req("GET", "/creative/session/" + sid)
        last = data.get("session") or {}
        if last.get("status") in DONE_STATUS:
            return last
        time.sleep(2)
    pytest.fail("会话 %s 在 %ss 内未到终态，最后状态=%s"
                % (sid, timeout, (last or {}).get("status")))


def _png_data_url(w=384, h=240):
    """造一张有色彩层次的测试图（data URL，端点支持 data: 前缀）。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (w, h), (16, 18, 38))
    d = ImageDraw.Draw(img)
    for y in range(0, h, 10):
        d.line([(0, y), (w, y + 46)],
               fill=(int(255 * y / h), 70, 210 - int(150 * y / h)), width=5)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def session_id():
    """建一个临时会话，用例结束删除（保持库干净）。"""
    created = _req("POST", "/creative/session/create",
                   {"title": "在线 e2e 临时会话", "mode": "主题",
                    "input": {"text": THEME}})
    sid = (created.get("session") or {}).get("session_id")
    assert sid, "创建会话失败：%s" % json.dumps(created, ensure_ascii=False)[:300]
    try:
        yield sid
    finally:
        try:
            _req("DELETE", "/creative/session/" + sid)
        except Exception:  # noqa: BLE001 - 清理失败不影响断言结论
            pass


# ----------------------------------------------------------------------
# 1. 连通性
# ----------------------------------------------------------------------
def test_a_model_list_and_test_chat():
    """模型列表可拉取 + 测试对话真实返回内容与模型名。"""
    lst = _req("GET", "/creative/models")
    assert isinstance(lst.get("models"), list), "模型列表结构异常：%s" % str(lst)[:200]

    d = _req("POST", "/creative/test-chat", {"message": "只回复两个字：可用"})
    assert (d.get("content") or "").strip(), "测试对话未返回内容：%s" % str(d)[:300]
    assert (d.get("model") or "").strip(), "测试对话未回传模型名"


# ----------------------------------------------------------------------
# 2. 灵感触发（主题 / 词条组合）
# ----------------------------------------------------------------------
def test_b_inspire_theme_returns_cards():
    d = _req("POST", "/creative/inspire", {"mode": "theme", "theme": THEME})
    cards = d.get("cards") or {}
    assert any(cards.get(k) for k in ("visual", "story", "mood")), \
        "主题灵感未产出任何卡片：%s" % json.dumps(d, ensure_ascii=False)[:300]
    assert d.get("gen_id"), "灵感结果未入库（gen_id 为空）"
    assert (d.get("model") or "").strip(), "灵感结果未标注模型"


def test_c_inspire_word_combo_returns_cards():
    items = [{"zh": "霓虹灯", "en": "neon lights", "group": "光影"},
             {"zh": "旗袍", "en": "cheongsam", "group": "服饰"},
             {"zh": "雨夜", "en": "rainy night", "group": "天气"}]
    d = _req("POST", "/creative/inspire", {"mode": "word_combo", "items": items})
    cards = d.get("cards") or {}
    assert any(cards.get(k) for k in ("visual", "story", "mood")), \
        "词条灵感未产出任何卡片：%s" % json.dumps(d, ensure_ascii=False)[:300]
    assert d.get("source_items"), "词条灵感未回传来源词条"


def test_d_polish_returns_english_prompt():
    items = [{"zh": "雨夜", "en": "rainy night"},
             {"zh": "霓虹灯", "en": "neon lights"},
             {"zh": "旗袍", "en": "cheongsam"},
             {"zh": "雨伞", "en": "umbrella"}]
    d = _req("POST", "/creative/polish", {"items": items})
    en = (d.get("en_prompt") or "").strip()
    assert en, "润色未返回英文提示词：%s" % json.dumps(d, ensure_ascii=False)[:300]
    assert len(en) >= 20, "润色英文提示词过短：%r" % en[:80]
    assert d.get("gen_id"), "润色结果未入库（gen_id 为空）"


def test_e_dictionary_search_returns_refined_tags():
    """检索契约：返回精炼词条（tag_id/zh/en/category/hit_score），按分排序。"""
    d = _req("POST", "/creative/dictionary/search",
             {"query": "霓虹", "top_k": 5})
    items = d.get("items") or []
    assert items, "检索『霓虹』未命中任何词条（词库可能未 seed）"
    for it in items:
        for k in ("tag_id", "zh", "en", "category", "hit_score"):
            assert k in it, "精炼词条缺字段 %s：%s" % (k, json.dumps(it, ensure_ascii=False))
    scores = [it["hit_score"] for it in items]
    assert scores == sorted(scores, reverse=True), "检索结果未按命中分降序"


# ----------------------------------------------------------------------
# 3. 创作链全流程 + 多轮追问（工作台核心）
# ----------------------------------------------------------------------
def test_f_session_full_flow_then_refine(session_id):
    """start（后台跑）→ 终态完成 → 产出/节点/记录/token；再 refine 进入第 2 轮。"""
    _req("POST", "/creative/session/%s/start" % session_id,
         {"mode": "主题", "text": THEME})

    s = _wait_session(session_id)
    assert s.get("status") == "已完成", "创作未成功完成，状态=%s" % s.get("status")

    nodes = s.get("nodes") or []
    types = [n.get("node_type") for n in nodes]
    assert "主题输入" in types, "缺『主题输入』节点：%s" % types
    assert "意图解析" in types, "缺『意图解析』节点：%s" % types
    assert "提示词产出" in types, "缺『提示词产出』节点：%s" % types
    # 节点状态色（手册）：完成 / 进行中 / 警告(缺词) / 失败
    assert all(n.get("status") in ("完成", "进行中", "警告", "失败") for n in nodes), \
        "存在非法节点状态：%s" % [(n.get("node_type"), n.get("status")) for n in nodes]
    # CLOSE-01：会话到达终态后，画布不应再残留「进行中」节点
    stuck = [(n.get("node_type"), n.get("status")) for n in nodes
             if n.get("status") == "进行中"]
    assert not stuck, "会话已完成但节点未收敛（CLOSE-01）：%s" % stuck

    recs = s.get("records") or []
    outs = [r for r in recs if r.get("type") == "输出"]
    assert outs, "缺『输出』记录"
    tool = outs[-1].get("tool_data") or {}
    assert (tool.get("prompt_en") or "").strip(), "产出缺英文提示词"
    assert (tool.get("prompt_zh") or "").strip(), "产出缺中文提示词"

    # 模型与 token 指标必须落到记录上（前端要展示「累计 token / 命中率」）
    assert (outs[-1].get("model") or "").strip(), "产出记录未标注模型"
    tok_recs = [r for r in recs if (r.get("in_tokens") or 0) > 0]
    assert tok_recs, "没有任何记录带 token 指标（usage 未落库）"
    assert any(r.get("duration_ms") for r in tok_recs), "LLM 调用记录缺耗时"

    assert int(s.get("round_no") or 0) == 1, "首轮 round_no 应为 1"

    # ---- 第 2 轮：追问润色 ----
    _req("POST", "/creative/session/%s/refine" % session_id,
         {"text": "把旗袍换成风衣，雨小一点"})
    s2 = _wait_session(session_id)
    assert int(s2.get("round_no") or 0) == 2, \
        "追问后 round_no 应为 2，实际 %s" % s2.get("round_no")

    r2 = [n for n in (s2.get("nodes") or []) if int(n.get("round_no") or 0) == 2]
    assert r2, "第 2 轮没有任何节点（轮次未落到节点上）"
    assert len(s2.get("nodes") or []) > len(nodes), "追问后节点未追加"

    r2_out = [r for r in (s2.get("records") or [])
              if r.get("type") == "输出" and int(r.get("round_no") or 0) == 2]
    assert r2_out, "第 2 轮缺『输出』记录"
    assert (r2_out[-1].get("tool_data") or {}).get("prompt_en"), "第 2 轮产出缺英文提示词"


# ----------------------------------------------------------------------
# 4. 生成历史 / 用量聚合
# ----------------------------------------------------------------------
def test_g_gen_history_persisted():
    d = _req("GET", "/creative/gen_history?limit=20")
    items = d.get("items") or []
    assert items, "生成历史为空（灵感/润色都未落库）"
    kinds = {it.get("kind") for it in items}
    assert kinds & {"inspire", "polish", "inspire_image", "img2story"}, \
        "生成历史里没有创意类记录：%s" % kinds
    assert all(it.get("gen_id") for it in items), "存在无 gen_id 的历史记录"


def test_h_usage_aggregates_tokens():
    """用量聚合契约：按模型聚合 {model, total_tokens, call_count, last_used}。"""
    d = _req("GET", "/creative/usage")
    items = d.get("items") or []
    assert items, "用量聚合为空（creative_records 无 token 记录）"
    for it in items:
        for k in ("model", "total_tokens", "call_count", "last_used"):
            assert k in it, "用量聚合缺字段 %s：%s" % (k, json.dumps(it, ensure_ascii=False))
    assert any((it.get("total_tokens") or 0) > 0 for it in items), \
        "用量聚合里总 token 全为 0：%s" % json.dumps(items, ensure_ascii=False)[:300]
    assert any((it.get("call_count") or 0) > 0 for it in items), "用量聚合调用次数全为 0"


# ----------------------------------------------------------------------
# 5. 视觉类（额外门控：模型需支持图片输入）
# ----------------------------------------------------------------------
@pytest.mark.skipif(not VISION_ON, reason="视觉用例需 MANJU_ONLINE_VISION=1")
def test_i_img2story_from_image():
    d = _req("POST", "/creative/img2story", {"image_url": _png_data_url()})
    assert (d.get("character_brief") or "").strip(), "从图到故事缺人物小传"
    assert (d.get("scene_setup") or "").strip(), "从图到故事缺场景设定"
    assert d.get("plot_hook") or d.get("shot_inspiration"), "从图到故事缺钩子/分镜"
    assert d.get("gen_id"), "从图到故事未入库"


@pytest.mark.skipif(not VISION_ON, reason="视觉用例需 MANJU_ONLINE_VISION=1")
def test_j_inspire_image_from_image():
    d = _req("POST", "/creative/inspire_image", {"image_url": _png_data_url()})
    cards = d.get("cards") or {}
    assert any(cards.get(k) for k in ("visual", "story", "mood")), \
        "看图灵感未产出卡片：%s" % json.dumps(d, ensure_ascii=False)[:300]
    assert d.get("gen_id"), "看图灵感未入库"
