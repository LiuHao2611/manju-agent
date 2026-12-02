"""正向回归测试：Ollama(qwen2.5:7b) 在线时，五阶段函数确实调用模型并返回真实结果（非兜底）。

Ollama 或 qwen2.5:7b 不可用时整体跳过，避免环境依赖导致误失败。
"""
import os
import sys
import json
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

import ai_local
import pytest


def _ollama_up():
    try:
        d = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5))
        return any(m["name"] == "qwen2.5:7b" for m in d.get("models", []))
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _ollama_up(), reason="Ollama/qwen2.5:7b 不可用，跳过真实模型调用")


MC = {"provider": "local", "model": "qwen2.5:7b"}


def test_p1_expand_story_real():
    r = ai_local.expand_story("一个少年在雨夜救下一只受伤的白猫。", model_config=MC)
    ds = r["detailed_story"]
    assert ds and ds.get("scenes"), "扩写未返回有效剧本"
    assert "fallback" not in r["meta"], "不应出现 fallback 标记"
    assert r["meta"].get("source") != "template"


def test_p3_build_segment_prompt_real():
    seg = ai_local.build_segment_prompt(
        {"scene_description": "雨夜街道"},
        [{"shot_type": "close_up", "camera_movement": "static"}],
        [],
    )
    assert seg and any(c.isalpha() and ord(c) < 128 for c in seg), "分镜提示词应含英文"
    assert "模板" not in seg, "不应回退模板"


def test_p4_translate_to_sd_prompt_real():
    en_p, _ = ai_local.translate_to_sd_prompt("一只白猫蹲在窗台看雨")
    assert en_p and any(c.isalpha() and ord(c) < 128 for c in en_p), "出图提示词应含英文"
