# -*- coding: utf-8 -*-
"""图生图·提示词反推（two-stage 在线）单元测试。

隔离策略：mock creative.llm.chat（视觉/文本模型调用）+ _load_online_cfg + 落库 IO，
不触达真实网络与数据库，保证可重复、非零退出。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/

from unittest.mock import MagicMock, patch
import pytest

import features.reverse_prompt as rp
from common import ApiError, ERROR_CODES


def _msg(content):
    return {"content": content, "usage": {}, "model": "x"}


# ---------- _ext_json 容错 ----------
def test_ext_json_plain():
    assert rp._ext_json('{"a":1}') == {"a": 1}


def test_ext_json_fenced():
    assert rp._ext_json("```json\n{\"a\":1}\n```") == {"a": 1}


def test_ext_json_textwrap():
    assert rp._ext_json("结果：{\"a\":1} 结束") == {"a": 1}


def test_ext_json_invalid():
    assert rp._ext_json("not json at all") is None


# ---------- _bytes_to_data_url ----------
def test_bytes_to_data_url_png():
    url, mime = rp._bytes_to_data_url(b"\x89PNG\r\n\x1a\nxxxx")
    assert mime == "image/png"
    assert url.startswith("data:image/png;base64,")


def test_bytes_to_data_url_empty():
    with pytest.raises(ApiError):
        rp._bytes_to_data_url(b"")


# ---------- 阶段1 视觉反推 ----------
def test_stage1_vision_ok():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    with patch.object(rp, "chat") as mock_chat:
        mock_chat.return_value = _msg(
            '{"prompt":"a","negative_prompt":"b","subject":"s",'
            '"composition":"c","style":"st","tags":["t1"]}')
        draft = rp._stage1_vision("data:url", {"language": "zh"}, cfg)
    assert draft["prompt"] == "a"
    assert draft["tags"] == ["t1"]
    args, kwargs = mock_chat.call_args
    assert kwargs["model"] == "vm"
    content = args[0][1]["content"]
    assert any(c.get("type") == "image_url" for c in content), "必须用 image_url content part"


def test_stage1_vision_fail_none():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    with patch.object(rp, "chat", return_value=None), \
         patch.object(rp, "last_error", return_value="timeout"):
        with pytest.raises(ApiError) as ei:
            rp._stage1_vision("data:url", {}, cfg)
    assert "视觉反推（阶段1）" in ei.value.message


# ---------- 阶段2 文本润色 ----------
def test_stage2_polish_ok():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    draft = {"prompt": "a", "negative_prompt": "b", "subject": "s",
             "composition": "c", "style": "st", "tags": ["t1"]}
    with patch.object(rp, "chat") as mock_chat:
        mock_chat.return_value = _msg(
            '{"final_prompt":"fa","final_negative":"fb","subject":"s2",'
            '"composition":"c2","style":"st2","tags":["t2"]}')
        final = rp._stage2_polish(draft, {}, cfg)
    assert final["final_prompt"] == "fa"
    assert final["polish_failed"] is False


def test_stage2_polish_fallback():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    draft = {"prompt": "a", "negative_prompt": "b", "subject": "s",
             "composition": "c", "style": "st", "tags": ["t1"]}
    with patch.object(rp, "chat", return_value=None):
        final = rp._stage2_polish(draft, {}, cfg)
    assert final["final_prompt"] == "a"        # 回退阶段1
    assert final["polish_failed"] is True


# ---------- 两阶段主流程（mock 落库） ----------
def test_reverse_two_stage_flow():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    with patch.object(rp, "_load_online_cfg", return_value=cfg), \
         patch.object(rp, "chat") as mock_chat, \
         patch.object(rp, "_save_reverse_record", return_value=("rid123", "/fake.png")):
        mock_chat.side_effect = [
            _msg('{"prompt":"a","negative_prompt":"b","subject":"s",'
                 '"composition":"c","style":"st","tags":["t1"]}'),
            _msg('{"final_prompt":"fa","final_negative":"fb","subject":"s2",'
                 '"composition":"c2","style":"st2","tags":["t2"]}'),
        ]
        res = rp.reverse_two_stage(b"\x89PNG\r\n\x1a\nxxxx", {"language": "zh"})
    assert res["rid"] == "rid123"
    assert res["final_prompt"] == "fa"
    assert res["stage1_model"] == "vm"
    assert res["stage2_model"] == "m"
    assert res["polish_failed"] is False


def test_reverse_no_online():
    cfg = {"api_key": "", "model": "", "base_url": "", "vision_model": ""}
    with patch.object(rp, "_load_online_cfg", return_value=cfg):
        with pytest.raises(ApiError) as ei:
            rp.reverse_two_stage(b"\x89PNG\r\n\x1a\nxxxx", {})
    assert "未配置在线模型" in ei.value.message


# ---------- 落库字段校验 ----------
def test_save_reverse_record_inserts():
    cfg = {"api_key": "k", "model": "m", "base_url": "u", "vision_model": "vm"}
    draft = {"prompt": "a", "negative_prompt": "b", "subject": "s",
             "composition": "c", "style": "st", "tags": ["t1"]}
    final = {"final_prompt": "fa", "final_negative": "fb", "subject": "s2",
             "composition": "c2", "style": "st2", "tags": ["t2"], "polish_failed": False}
    fake_conn = MagicMock()
    with patch.object(rp, "get_conn", return_value=fake_conn), \
         patch.object(rp, "insert_row") as mock_insert, \
         patch("os.makedirs"), \
         patch("builtins.open", MagicMock()):
        rid, sp = rp._save_reverse_record(b"img", "image/png", draft, final, cfg,
                                          {"language": "zh", "detail": "standard", "style_preset": "general"})
    assert rid and sp
    assert mock_insert.called
    data = mock_insert.call_args[0][2]
    assert data["rid"] == rid
    assert data["final_prompt"] == "fa"
    assert data["tags"] == '["t2"]'        # 存 json 字符串
    assert data["stage1_model"] == "vm"


# ---------- 错误码登记 ----------
def test_error_codes_registered():
    import re
    src = open(os.path.join(os.path.dirname(rp.__file__), "reverse_prompt.py"),
               encoding="utf-8").read()
    names = set(re.findall(r'ApiError\(\s*"([A-Z_]+)"', src))
    reverse_names = {n for n in names if n.startswith("REVERSE_")}
    assert reverse_names, "应至少存在一个 REVERSE_* 错误码"
    for n in reverse_names:
        assert n in ERROR_CODES, "未登记错误码: %s" % n
