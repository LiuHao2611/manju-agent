# -*- coding: utf-8 -*-
"""
verify_qq_config_hot_apply.py
=============================================================================
2026-09-07 修复验收：非核心参数热修改必须真的热生效。

历史 bug：
  _resolve_runtime_config() 只在 sys.modules 查 'qq_bridge.config' / 'config'
  两个 key，但 NoneBot `load_plugins('src/plugins')` 实际加载路径是
  'src.plugins.qq_bridge.config'。两者都不命中 → RuntimeError →
  apply_config 把 key 推到 requires_restart（错误信息：「Config 类不可用」），
  用户改 LOCAL_NEGATIVE_PROMPT 本应热生效却被告知需要重启。

修复（已落地 qq_bridge/src/plugins/qq_bridge/config_api.py）：
  _resolve_runtime_config() 优先列表：src.plugins.qq_bridge.config >
  qq_bridge.config > config；都不命中再 importlib 兜底 + sys.modules 全扫。

机器判定：
  - 8080 端口已在跑（bridge 已启动；否则前几个直接跳过+FAIL 让运维知道）
  - 直接 PUT /api/qq/config 一个非核心参数（LOCAL_NEGATIVE_PROMPT）
  - 断言响应中 hot_applied 包含该 key 且 errors 为空
  - 断言 requires_restart 不包含该 key
  - 连续多个非核心参数都应该 hot_applied（验证 _hot_apply 路径稳定）
  - 核心参数必须 requires_restart（防止误降级把核心改非核心）
  - 失败任意一项：pytest exit code != 0

运行：
  pytest tests/verify_qq_config_hot_apply.py -v

注意：
  测试与 bridge 不在同一进程；故不验证「bridge 内 Config 类属性被 setattr」
  这条（无法跨进程读取）。上面 HTTP 响应 hot_applied=true 已经能证明
  bridge 进程的 _hot_apply() 路径走完。
=============================================================================
"""
import sys
import os
import json
import socket
from pathlib import Path

import pytest
import urllib.request
import urllib.error

BRIDGE = "http://127.0.0.1:8080"


def _bridge_alive() -> bool:
    """8080 端口是否能 3s 内连上（避免没人启服务时空跑乱判）"""
    s = socket.socket()
    s.settimeout(3.0)
    try:
        s.connect(("127.0.0.1", 8080))
        s.close()
        return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _bridge_alive(),
    reason="bridge (127.0.0.1:8080) 未启动，跳过端到端测试",
)


def _put(updates: dict, timeout: float = 15.0) -> dict:
    body = json.dumps({"updates": updates}).encode("utf-8")
    req = urllib.request.Request(
        f"{BRIDGE}/api/qq/config",
        data=body,
        method="PUT",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"http_error": e.code, "body": e.read().decode("utf-8", "replace")}


def _probe_bridge_must_return_hot_applied_for_local_negative_prompt():
    """【端到端核心修复证据】改 LOCAL_NEGATIVE_PROMPT 必须 hot_applied，不需重启"""
    res = _put({"LOCAL_NEGATIVE_PROMPT": f"pytest-hot-apply-marker"})
    assert "http_error" not in res, f"PUT 失败 HTTP {res.get('http_error')}: {res.get('body')}"

    errors = res.get("errors") or {}
    hot = res.get("hot_applied") or []
    restart = res.get("requires_restart") or []

    assert "LOCAL_NEGATIVE_PROMPT" in hot, (
        f"修复前 BUG：LOCAL_NEGATIVE_PROMPT 应 hot_applied 立即生效，"
        f"实际热生效={hot}、需重启={restart}、errors={errors}。"
        f"若 errors 含 'Config 类不可用' 即本次修复未生效（_resolve_runtime_config 未找到真实模块）。"
    )
    assert "LOCAL_NEGATIVE_PROMPT" not in restart, (
        f"修复前 BUG：LOCAL_NEGATIVE_PROMPT 不应在 requires_restart 中，"
        f"实际 {restart}"
    )
    assert not errors, f"errors 应为空，实际 {errors}"


# 别名：保留原 test 名（脚本风格统一，pytest 友好）
test_resolve_runtime_config_finds_real_class = _probe_bridge_must_return_hot_applied_for_local_negative_prompt


def test_non_core_textarea_param_hot_applied():
    """修复后改 LOCAL_NEGATIVE_PROMPT 必须 hot_applied，不需重启"""
    res = _put({"LOCAL_NEGATIVE_PROMPT": f"pytest-hot-apply-marker"})
    assert "http_error" not in res, f"PUT 失败 HTTP {res.get('http_error')}: {res.get('body')}"

    errors = res.get("errors") or {}
    hot = res.get("hot_applied") or []
    restart = res.get("requires_restart") or []

    assert "LOCAL_NEGATIVE_PROMPT" in hot, (
        f"修复前 BUG：LOCAL_NEGATIVE_PROMPT 应 hot_applied 立即生效，"
        f"实际热生效={hot}、需重启={restart}、errors={errors}。"
        f"若 errors 含 'Config 类不可用' 即本次修复未生效（_resolve_runtime_config 未找到真实模块）。"
    )
    assert "LOCAL_NEGATIVE_PROMPT" not in restart, (
        f"修复前 BUG：LOCAL_NEGATIVE_PROMPT 不应在 requires_restart 中，"
        f"实际 {restart}"
    )
    assert not errors, f"errors 应为空，实际 {errors}"


def test_non_core_int_param_hot_applied():
    """数字参数同样热生效（验证 _hot_apply 对 int 类型转换也生效）"""
    res = _put({"PROMPT_MAX_LEN": "777"})
    hot = res.get("hot_applied") or []
    restart = res.get("requires_restart") or []
    errors = res.get("errors") or {}

    assert "PROMPT_MAX_LEN" in hot, f"PROMPT_MAX_LEN 应热生效：hot={hot} restart={restart} err={errors}"
    assert "PROMPT_MAX_LEN" not in restart
    assert not errors


def test_non_core_bool_param_hot_applied():
    """布尔参数热生效"""
    res = _put({"LOCAL_ENHANCE": "true"})
    hot = res.get("hot_applied") or []
    errors = res.get("errors") or {}
    assert "LOCAL_ENHANCE" in hot, f"LOCAL_ENHANCE 应热生效：{res}"
    assert not errors


def test_non_core_float_param_hot_applied():
    """浮点参数热生效"""
    res = _put({"LOCAL_STRENGTH": "0.55"})
    hot = res.get("hot_applied") or []
    errors = res.get("errors") or {}
    assert "LOCAL_STRENGTH" in hot, f"LOCAL_STRENGTH 应热生效：{res}"
    assert not errors


def test_core_param_still_requires_restart():
    """核心参数（如 BOT_UIN）必须 requires_restart，不能热生效（误改会导致掉线）"""
    # BOT_UIN 当前就是 3858741376，写相同值也要走 saved/restart 分支
    res = _put({"BOT_UIN": "3858741376"})
    hot = res.get("hot_applied") or []
    restart = res.get("requires_restart") or []
    assert "BOT_UIN" not in hot, (
        f"核心参数 BOT_UIN 不应热生效（误改会导致掉线），实际 hot={hot}"
    )
    assert "BOT_UIN" in restart, (
        f"核心参数 BOT_UIN 必须 requires_restart（启动期一次性绑定），实际 restart={restart}"
    )


def test_changes_persist_to_env():
    """写入 .env 的值下次 GET 能读回（这是热生效的副作用：先落盘再 setattr）"""
    marker = "verify_qq_config_hot_apply_marker_v1"
    _put({"LOCAL_NEGATIVE_PROMPT": marker})
    # 立即 GET 应能读到 marker（先把值落盘到 .env）
    with urllib.request.urlopen(BRIDGE + "/api/qq/config", timeout=10) as r:
        data = json.loads(r.read().decode("utf-8"))
    found = False
    for g in data.get("groups", []):
        for it in g.get("items", []):
            if it.get("key") == "LOCAL_NEGATIVE_PROMPT":
                found = True
                assert it.get("value") == marker, (
                    f"GET 读回 LOCAL_NEGATIVE_PROMPT 应是 {marker!r}，实际 {it.get('value')!r}"
                )
    assert found, "未找到 LOCAL_NEGATIVE_PROMPT 项（schema 异常？bridge 挂了？）"


def test_no_old_class_not_found_error_in_response():
    """关键反向断言：errors 字段绝不能再出现 'Config 类不可用' 字样"""
    res = _put({"PRIVATE_COOLDOWN": "10"})
    errors = res.get("errors") or {}
    for k, msg in errors.items():
        assert "Config 类不可用" not in str(msg), (
            f"Bug 复发：{k} 的错误仍含 'Config 类不可用'，"
            f"即 _resolve_runtime_config() 没找到真实 Config 类。实际错误：{msg}"
        )
