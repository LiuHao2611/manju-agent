"""回归测试：ComfyUI 短暂离线后，/object_info 的失败结果**不得被永久缓存**。

真实故障（2026-09-06）：用户在图生图导入工作流时后端 500：
  「节点 2（CFGGuider）有 1 个控件参数无法还原：拿不到该节点类型的控件名序列」
日志显示后端进程早期 ComfyUI 离线（WinError 10061），失败结果（None）被写进
`_WIDGET_NAMES_CACHE`；之后 ComfyUI 恢复在线，缓存仍返回 None，且不发任何请求
（表现为 3.6ms 就返回 500），只能靠重启后端绕过。

修复：_comfy_widget_names / _comfy_widget_defaults 只在**成功**时写缓存，
失败直接返回、不写缓存，下次导入自动重试。
"""
import io
import json
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402

# CFGGuider 的 /object_info 真实响应结构（required: model/positive/negative + cfg FLOAT）
CFGGUIDER_INFO = {
    "CFGGuider": {
        "input": {
            "required": {
                "model": ["MODEL", {}],
                "positive": ["CONDITIONING", {}],
                "negative": ["CONDITIONING", {}],
                "cfg": ["FLOAT", {"default": 8.0, "min": 0.0, "max": 100.0}],
            }
        },
        "output": ["GUIDER"],
    }
}


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _patch_offline(monkeypatch):
    """模拟 ComfyUI 未启动：urlopen 抛 WinError 10061 同款连接拒绝。"""

    def _boom(url, *a, **kw):
        raise urllib.error.URLError("[WinError 10061] 由于目标计算机积极拒绝，无法连接。")

    monkeypatch.setattr(ai_local.urllib.request, "urlopen", _boom)


def _patch_online(monkeypatch, payload=None):
    """模拟 ComfyUI 在线：urlopen 返回 /object_info/<type> 的真实结构。"""
    payload = payload or CFGGUIDER_INFO

    def _ok(url, *a, **kw):
        return _FakeResponse(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(ai_local.urllib.request, "urlopen", _ok)


@pytest.fixture(autouse=True)
def _clean_cache():
    ai_local._WIDGET_NAMES_CACHE.clear()
    ai_local._WIDGET_DEFAULTS_CACHE.clear()
    yield
    ai_local._WIDGET_NAMES_CACHE.clear()
    ai_local._WIDGET_DEFAULTS_CACHE.clear()


def test_offline_failure_is_not_cached(monkeypatch):
    """ComfyUI 离线时拿不到序列，但**不得**把 None 写进缓存。"""
    _patch_offline(monkeypatch)
    assert ai_local._comfy_widget_names("CFGGuider") is None
    assert "CFGGuider" not in ai_local._WIDGET_NAMES_CACHE, "失败结果被缓存 → ComfyUI 恢复后仍会 500"


def test_names_recovered_after_comfy_back_online(monkeypatch):
    """离线→在线：同一节点类型必须能重新拿到控件名序列（核心回归）。"""
    _patch_offline(monkeypatch)
    assert ai_local._comfy_widget_names("CFGGuider") is None

    _patch_online(monkeypatch)
    seq = ai_local._comfy_widget_names("CFGGuider")
    assert seq == [("cfg", False)], seq
    assert ai_local._WIDGET_NAMES_CACHE["CFGGuider"] == [("cfg", False)]


def test_success_still_cached(monkeypatch):
    """成功结果仍然缓存（避免每次导入都打 HTTP）。"""
    calls = {"n": 0}

    def _ok(url, *a, **kw):
        calls["n"] += 1
        return _FakeResponse(json.dumps(CFGGUIDER_INFO).encode("utf-8"))

    monkeypatch.setattr(ai_local.urllib.request, "urlopen", _ok)
    ai_local._comfy_widget_names("CFGGuider")
    ai_local._comfy_widget_names("CFGGuider")
    assert calls["n"] == 1, "成功结果未命中缓存，会拖慢导入"


def test_defaults_failure_is_not_cached(monkeypatch):
    """_comfy_widget_defaults 同理：离线时的空结果不得缓存。"""
    _patch_offline(monkeypatch)
    assert ai_local._comfy_widget_defaults("CFGGuider") == {}
    assert "CFGGuider" not in ai_local._WIDGET_DEFAULTS_CACHE

    _patch_online(monkeypatch)
    assert ai_local._comfy_widget_defaults("CFGGuider") == {"cfg": 8.0}


def test_real_comfy_cfgguider_if_online():
    """ComfyUI 在线时，用真实 /object_info 验证 CFGGuider 可解析（跳过当离线）。"""
    try:
        seq = ai_local._comfy_widget_names("CFGGuider")
    except Exception:
        pytest.skip("ComfyUI 未启动")
    if seq is None:
        pytest.skip("ComfyUI 未启动或 CFGGuider 未注册")
    assert seq == [("cfg", False)], seq
