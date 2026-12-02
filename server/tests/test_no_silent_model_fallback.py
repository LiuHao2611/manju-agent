"""回归测试：五阶段调模型必须"调用不到就报错"，禁止任何静默兜底。

覆盖 P1 扩写/提取、P2 分场、P3 分镜翻译润色、P4 出图提示词、参考图/漫画分镜、创意工坊。
模拟「本地 Ollama 离线」与「在线模型不可用」两种失败，断言对应函数抛 ModelUnavailableError，
而不是返回模板/规则/原文兜底结果。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

import ai_local
import pytest


def _raise_model_unavailable(*args, **kwargs):
    raise ai_local.ModelUnavailableError("模拟：模型调用不可用")


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    # 本地 Ollama 调不通
    monkeypatch.setattr(ai_local, "ollama_chat", _raise_model_unavailable)
    monkeypatch.setattr(ai_local, "ollama_available", lambda *a, **k: False)
    # 在线模型调不通（_call_online_llm 返回 (None, meta)）
    monkeypatch.setattr(
        ai_local, "_call_online_llm",
        lambda prompt, cfg: (None, {"error": "模拟：在线模型不可用"}),
    )


def test_p1_expand_story_local_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.expand_story(
            "一个关于勇气的故事。",
            model_config={"provider": "local", "model": "x"},
        )


def test_p1_expand_story_online_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.expand_story(
            "一个关于勇气的故事。",
            model_config={"provider": "online", "model": "gpt",
                          "apiBase": "http://x", "apiKey": "y"},
        )


def test_p3_build_segment_prompt_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.build_segment_prompt(
            {"scene_description": "海边日落"},
            [{"shot_type": "medium", "camera_movement": "static"}],
            [],
        )


def test_p3_enhance_with_ollama_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.enhance_with_ollama("一段场景描述")


def test_p4_translate_to_sd_prompt_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.translate_to_sd_prompt("一只白猫蹲在窗台")


def test_p1_comic_panels_raise():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local._split_story_to_panels("小猫在花园发现了礼物", "写实", panels=4)


def test_creative_workshop_raises():
    with pytest.raises(ai_local.ModelUnavailableError):
        ai_local.generate_creative("一个逆袭的年轻人")
