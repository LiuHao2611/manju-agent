import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import online_video_gen as ovg


def test_aggregate_merges_and_dedupes(monkeypatch):
    calls = []

    def fake(provider, base, key):
        calls.append((provider, base, key))
        if provider == "volcano":
            return {"models": ["doubao-seedance-2-0-mini-260615", "doubao-seedance-2-0-260128"],
                    "source": "remote", "note": None}
        return {"models": ["doubao-seedance-2-0-mini-260615", "kling-v1"],
                "source": "remote", "note": None}

    monkeypatch.setattr(ovg, "get_online_video_models", fake)
    r = ovg.aggregate_video_models([
        {"name": "主账号", "provider": "volcano", "baseUrl": "https://a", "apiKey": "k1"},
        {"name": "备用", "provider": "openai", "baseUrl": "https://b", "apiKey": "k2"},
    ])
    assert len(calls) == 2
    ids = {m["id"] for m in r["models"]}
    assert ids == {"doubao-seedance-2-0-mini-260615", "doubao-seedance-2-0-260128", "kling-v1"}
    mini = [m for m in r["models"] if m["id"] == "doubao-seedance-2-0-mini-260615"][0]
    assert mini["source"] == "主账号/备用"
    assert r["source"] == "remote"
    assert r["note"] is None


def test_aggregate_skips_incomplete(monkeypatch):
    seen = []
    monkeypatch.setattr(
        ovg, "get_online_video_models",
        lambda p, b, k: (seen.append((p, b, k)) or {"models": ["x"], "source": "remote"}),
    )
    r = ovg.aggregate_video_models([
        {"provider": "volcano"},  # 无 base/key → 跳过
        {"name": "ok", "provider": "volcano", "baseUrl": "u", "apiKey": "k"},
    ])
    assert [m["id"] for m in r["models"]] == ["x"]
    assert len(seen) == 1


def test_aggregate_empty_returns_fallback(monkeypatch):
    monkeypatch.setattr(ovg, "get_online_video_models",
                        lambda p, b, k: {"models": [], "source": "fallback"})
    r = ovg.aggregate_video_models([
        {"name": "a", "provider": "volcano", "baseUrl": "u", "apiKey": "k"},
    ])
    assert r["models"] == []
    assert r["source"] == "fallback"


def test_aggregate_single_failure_isolated(monkeypatch):
    def fake(p, b, k):
        if p == "volcano":
            raise RuntimeError("boom")
        return {"models": ["ok-model"], "source": "remote"}

    monkeypatch.setattr(ovg, "get_online_video_models", fake)
    r = ovg.aggregate_video_models([
        {"name": "bad", "provider": "volcano", "baseUrl": "u", "apiKey": "k"},
        {"name": "good", "provider": "openai", "baseUrl": "u2", "apiKey": "k2"},
    ])
    assert [m["id"] for m in r["models"]] == ["ok-model"]
    assert "bad" in (r["note"] or "")
    assert "good" not in (r["note"] or "")
