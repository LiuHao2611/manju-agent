# -*- coding: utf-8 -*-
"""导演监督风险引擎（设计文档 §6）机器判定测试。

覆盖：
  - 各阶段 risk 规则（P1-P5）命中/静默
  - publish_review_if_risk：仅命中风险才推 director.review（悬浮球），无风险静默
纯函数 + mock WS 推送，断言 + 非零退出码。
"""
import os
import sys

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

import director.review_engine as re
from director.review_engine import evaluate_review, publish_review_if_risk


# ---------------- P4 ----------------
def test_p4_generate_failed_error():
    issues = evaluate_review("P4", {"failed": True, "reason": "comfy down"})
    assert any(i.code == "p4_generate_failed" and i.level == "error" for i in issues)


def test_p4_qc_fail_after_retries():
    issues = evaluate_review("P4", {"qc_passed": False, "retry_count": 2})
    assert any(i.code == "p4_qc_fail" for i in issues)
    issues2 = evaluate_review("P4", {"qc_passed": False, "retry_count": 0})
    assert any(i.code == "p4_qc_warn" for i in issues2)


def test_p4_normal_silent():
    assert evaluate_review("P4", {"failed": False, "qc_passed": True}) == []


# ---------------- P5 ----------------
def test_p5_missing_audio_risk():
    assert any(i.code == "p5_no_audio" for i in evaluate_review("P5", {"has_audio": False}))


def test_p5_audio_present_silent():
    assert evaluate_review("P5", {"has_audio": True, "tts_failed": False}) == []


def test_p5_tts_failed_risk():
    assert any(i.code == "p5_tts_failed" for i in evaluate_review("P5", {"tts_failed": True}))


def test_p5_duration_anomaly_risk():
    assert any(i.code == "p5_duration" for i in evaluate_review("P5", {"duration_anomaly": "0s"}))


# ---------------- P3 ----------------
def test_p3_unbound_shot_risk():
    assert any(i.code == "p3_unbound" for i in evaluate_review("P3", {"unbound_shots": [3]}))


def test_p3_missing_intent_risk():
    assert any(i.code == "p3_missing_intent" for i in evaluate_review("P3", {"missing_intent_shots": [1]}))


def test_p3_clean_silent():
    assert evaluate_review("P3", {"unbound_shots": [], "missing_intent_shots": []}) == []


# ---------------- P1 / P2 ----------------
def test_p1_missing_assets_risk():
    assert any(i.code == "p1_extract_missing" for i in evaluate_review("P1", {"missing_assets": ["张三"]}))


def test_p2_unmatched_risk():
    assert any(i.code == "p2_unmatched" for i in evaluate_review("P2", {"unmatched_mentions": ["宝剑"]}))


# ---------------- publish_review_if_risk：仅风险推前台 ----------------
def test_publish_only_on_risk(monkeypatch):
    calls = []
    monkeypatch.setattr(re.realtime, "publish_director_review",
                        lambda pid, data: calls.append((pid, data)))

    # 风险命中 → 推 director.review
    issues = publish_review_if_risk("prj1", "P4", {"failed": True, "reason": "x"})
    assert len(issues) >= 1
    assert len(calls) == 1
    assert calls[0][0] == "prj1"
    assert calls[0][1]["risk"] is True
    assert calls[0][1]["stage"] == "P4"

    # 无风险 → 静默，不推前台
    calls.clear()
    silent = publish_review_if_risk("prj1", "P4", {"failed": False, "qc_passed": True})
    assert silent == []
    assert calls == []
