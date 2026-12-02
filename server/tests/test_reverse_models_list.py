# -*- coding: utf-8 -*-
"""提示词反推·模型分类与列表单测（不烧额度）。

验证：
  1. looks_like_vision_model 不会把纯文本模型（如 doubao-seed-1-6-250615）
     误判为视觉模型，也不会把图像/视频/向量模型当视觉模型。
  2. list_reverse_models 返回阶段1 视觉模型 + 阶段2 文本模型，
     且视觉模型列表不含纯文本模型、不含图像生成/视频模型。
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import ai_local
import features.reverse_prompt as rp


def test_looks_like_vision_model_classification():
    # 真视觉/多模态模型
    vision = [
        "doubao-vision-pro-32k-241028",
        "doubao-1.5-vision-pro-250328",
        "doubao-seed-1-6-vision-250815",
        "kimi-k2-250905",
        "gpt-4o", "claude-3-5-sonnet", "gemini-2.0-flash",
        "qwen2.5-vl-72b", "glm-4v-plus",
    ]
    for m in vision:
        assert ai_local.looks_like_vision_model(m), "应判为视觉模型: " + m

    # 纯文本模型（绝不能被误判为视觉）
    text = [
        "doubao-seed-1-6-250615",        # 基础文本版，非 vision
        "doubao-seed-1-6-flash-250715",
        "deepseek-v4-pro-260425",
        "doubao-lite-128k-240428",
        "glm-4-7-251222",
    ]
    for m in text:
        assert not ai_local.looks_like_vision_model(m), "不应判为视觉模型(纯文本): " + m

    # 图像/视频/向量模型（非视觉理解）
    non_text = [
        "doubao-seedream-4-5-251128",    # 图像生成
        "doubao-seedance-2-0-260128",    # 视频
        "doubao-embedding-vision-250615",  # 向量（含 vision 字样但要排除）
        "doubao-embedding-text-240715",
    ]
    for m in non_text:
        assert not ai_local.looks_like_vision_model(m), "不应判为视觉模型(图像/视频/向量): " + m


def test_list_reverse_models_separates_stages(monkeypatch):
    """vision_models 与 text_models 正确分流，互不污染。"""
    monkeypatch.setattr(rp, "_load_online_cfg", lambda: {
        "api_key": "k", "model": "deepseek-v4-pro",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "vision_model": "doubao-vision-pro-32k-241028",
        "create_model": "deepseek-v4-pro",
    })
    # 用真实 /models 返回（不烧额度，只读命名规则）
    full = [
        "doubao-vision-pro-32k-241028", "doubao-seed-1-6-250615",
        "deepseek-v4-pro-260425", "doubao-seedream-4-5-251128",
        "doubao-embedding-vision-250615", "kimi-k2-250905",
    ]

    def fake_vision(provider, base_url, api_key):
        return {"models": [m for m in full if ai_local.looks_like_vision_model(m)],
                "source": "remote", "note": None}

    def fake_text(provider, base_url, api_key):
        return {"models": [m for m in full if not ai_local._looks_like_non_text_model(m)],
                "source": "remote", "note": None}

    monkeypatch.setattr(ai_local, "get_online_vision_models", fake_vision)
    monkeypatch.setattr(ai_local, "get_online_llm_models", fake_text)

    d = rp.list_reverse_models()
    vision = d["vision_models"]
    text = d["text_models"]

    # 视觉列表必须是真视觉模型，且不含纯文本/图像生成
    assert "doubao-vision-pro-32k-241028" in vision
    assert "kimi-k2-250905" in vision
    assert "doubao-seed-1-6-250615" not in vision, "纯文本模型不得进视觉列表"
    assert "doubao-seedream-4-5-251128" not in vision, "图像生成模型不得进视觉列表"
    assert "doubao-embedding-vision-250615" not in vision, "向量模型不得进视觉列表"

    # 文本列表含创作文本模型 + 视觉模型（多模态也能干文本），但不含图像生成
    assert "deepseek-v4-pro" in text
    assert "doubao-seedream-4-5-251128" not in text, "图像生成模型不得进文本列表"

    # 默认值正确
    assert d["vision_default"] == "doubao-vision-pro-32k-241028"
    assert d["text_default"] == "deepseek-v4-pro"
