# -*- coding: utf-8 -*-
"""回归：反推不得把图像生成模型当对话模型（2026-09-12 平台 400「未知错误」根因）。

复盘：_load_online_cfg() 曾取「在线图像生成」账号的 img.online.model
（=doubao-seedream-4-5-251128，图像生成模型）当对话模型，发到 /chat/completions
被平台拒绝（HTTP 400 does not support this api）；前端又因 alertError 签名写错，
把真实错误吞成「未知错误」。

本测试锁定四件事：
  ① 文本模型只从创作账号（create.online.model）取，绝不取图像账号的 model；
  ② 视觉模型取「视觉理解模型」框（img.online.visionModel）；
  ③ 无创作账号时 key 可回退 img，但 model 仍为空（不得用图像模型冒充对话模型）；
  ④ chat_stream 对非对话模型提前中文拦截（不发网络请求）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import features.reverse_prompt as rp  # noqa: E402

IMG_MODEL = "doubao-seedream-4-5-251128"   # 图像生成模型（不可作对话模型）
VISION_MODEL = "doubao-seed-1-6-250615"    # 多模态视觉模型
TEXT_MODEL = "deepseek-v3"                 # 创作文本模型


def _fake_conn():
    return type("C", (), {"close": lambda self: None})()


def test_load_online_cfg_never_uses_image_model(monkeypatch):
    fake_ms = {
        "img": {"online": {
            "apiKey": "k-img",
            "baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
            "model": IMG_MODEL,
            "visionModel": VISION_MODEL,
        }},
        "create": {"online": {
            "apiKey": "k-cre",
            "baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
            "model": TEXT_MODEL,
        }},
    }
    monkeypatch.setattr(db, "get_setting", lambda conn, key: fake_ms)
    monkeypatch.setattr(rp, "get_conn", _fake_conn)

    cfg = rp._load_online_cfg()
    assert cfg["model"] == TEXT_MODEL, "文本模型必须取创作账号，不能取图像生成模型"
    assert cfg["model"] != IMG_MODEL
    assert cfg["vision_model"] == VISION_MODEL
    assert cfg["api_key"] == "k-cre", "对话账号优先 create.online（与 chat_stream 同源）"


def test_load_online_cfg_no_create_account(monkeypatch):
    fake_ms = {
        "img": {"online": {
            "apiKey": "k-img",
            "baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
            "model": IMG_MODEL,
            "visionModel": VISION_MODEL,
        }},
    }
    monkeypatch.setattr(db, "get_setting", lambda conn, key: fake_ms)
    monkeypatch.setattr(rp, "get_conn", _fake_conn)

    cfg = rp._load_online_cfg()
    # 无创作账号：key 回退到 img（同一方舟账号时可用），但 model 必须为空
    assert cfg["api_key"] == "k-img"
    assert cfg["model"] == "", "无创作文本模型时不得回退到图像生成模型"
    assert cfg["vision_model"] == VISION_MODEL


def test_chat_stream_blocks_non_text_model(monkeypatch):
    import creative.llm as llm
    # 保证通过 key 检查，直接命中模型拦截（拦截发生在发网络请求之前）
    monkeypatch.setattr(llm, "ark_key", lambda: "test-key")

    evs = list(llm.chat_stream([{"role": "user", "content": "hi"}], model=IMG_MODEL))
    assert evs and evs[0]["type"] == "error", "图像模型应被提前拦截并 yield error"
    msg = evs[0]["error"]
    assert IMG_MODEL in msg
    assert "对话" in msg or "多模态" in msg or "图像" in msg


def test_looks_like_non_text_model_truth_table():
    from ai_local import _looks_like_non_text_model
    assert _looks_like_non_text_model(IMG_MODEL) is True
    assert _looks_like_non_text_model(VISION_MODEL) is False
    assert _looks_like_non_text_model(TEXT_MODEL) is False


def test_reverse_endpoint_reads_models_from_form():
    """契约锁定：反推端点必须用 Form(...) 读取前端 FormData 字段。

    否则 FastAPI 会把它们当查询参数(query)，前端 multipart 表单里发的
    vision_model/text_model 被静默丢弃 → 用户选的模型不生效（回落到错误模型 → 400）。
    """
    import io
    import re
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "routers.py")
    src = io.open(p, encoding="utf-8", errors="replace").read()
    m = re.search(r"async def t2i_reverse\(([\s\S]*?)\):", src)
    assert m, "找不到 t2i_reverse 定义"
    sig = m.group(1)
    for name in ("language", "detail", "style_preset", "vision_model", "text_model"):
        assert re.search(r"\b%s\s*:\s*str\s*=\s*Form\(" % name, sig), \
            "%s 必须用 Form(...) 读取（前端用 FormData 传）" % name

