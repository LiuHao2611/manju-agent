# -*- coding: utf-8 -*-
"""worker.handle_retry 的「确定性错误不重试」判定测试（REDUN-02：4xx 不重试）。

背景（2026-08-31 实测 BUG）：在线视频提交 lite-i2v-250428 返回 HTTP 404，
worker 仍按 30*2^n 退避重试 3 次（68s / 125s），叠加每次 ~30s 的 prompt+参考图
构建，一次注定失败的任务要 5~6 分钟才把 failed 反馈给用户 —— 用户体感
「点了半天没反应」。本测试锁定：4xx / 方舟业务错误码 一律跳过重试立即 failed；
429 / 5xx / 超时 / 连接错误 仍保留退避重试（瞬时错误）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from worker import _is_fatal_online_error  # noqa: E402


# ---- 不可重试（永久性错误）：期望 True = 立即 failed，跳过重试 ----
FATAL_CASES = [
    "在线视频提交失败（HTTP 404）：",
    "在线视频提交失败（HTTP 400）：bad request",
    "在线视频提交失败（HTTP 401）：unauthorized",
    "在线视频提交失败（HTTP 403）：forbidden",
    "在线视频提交失败（HTTP 402）：payment required",
    '{"error":{"code":"InvalidEndpointOrModel.NotFound","message":"The model or endpoint '
    'doubao-seedance-1-0-lite-i2v-250428 does not exist or you do not have access to it."}}',
    '{"error":{"code":"ModelNotOpen","message":"model not open"}}',
    "在线视频失败：{'id': 'cgt-x', 'status': 'failed', 'error': {'code': 'SetLimitExceeded', "
    "'message': 'Your account [2131119725] has reached the limit'}}",
    '{"error":{"code":"AuthenticationError"}}',
    '{"error":{"code":"InvalidParameter","message":"image generation is only supported by certain models"}}',
    '{"error":{"code":"MissingParameter","message":"missing `content` parameter"}}',
]

# ---- 可重试（瞬时错误）：期望 False = 允许退避重试 ----
RETRYABLE_CASES = [
    "在线视频提交失败（HTTP 429）：rate limited",
    "在线视频提交失败（HTTP 500）：internal error",
    "在线视频提交失败（HTTP 502）：bad gateway",
    "在线视频提交失败（HTTP 503）：service unavailable",
    "在线视频调用超时",
    "请求超时 timeout",
    "连接被拒绝 ConnectionError",
    "ComfyUI 未启动",
    "生成调用超时",
]


def test_fatal_errors_skip_retry():
    """4xx / 方舟业务错误码 → 立即 failed，不重试。"""
    for err in FATAL_CASES:
        assert _is_fatal_online_error(err) is True, \
            "应判为不可重试却放行了重试：%r" % err


def test_transient_errors_keep_retry():
    """429 / 5xx / 超时 / 连接错误 → 仍保留退避重试。"""
    for err in RETRYABLE_CASES:
        assert _is_fatal_online_error(err) is False, \
            "应保留重试却被判为不可重试：%r" % err


def test_empty_error_is_not_fatal():
    """空错误不判 fatal（交给既有重试上限收敛），避免误伤。"""
    assert _is_fatal_online_error("") is False
    assert _is_fatal_online_error(None) is False


def test_transient_wins_over_fatal():
    """同时命中瞬时与 fatal 标记时，瞬时优先（429 带 4xx 字样也要能重试）。"""
    # 429 是限流，虽然属 4xx，但退避后可恢复 —— 必须保留重试
    assert _is_fatal_online_error("HTTP 429 SetLimitExceeded") is False


# ---- 集成层：handle_retry 真的跳过重试（不真调 API，不消耗额度）----

def _fake_task():
    return {
        "task_id": "test-fatal-0001",
        "local_task_id": "loc-test",
        "retry_count": 0,
        "trace_id": "trace-test",
        "user_id": "u-test",
        "segment_id": "seg-test",
        "cost_credits": 0,
        "pre_auth_id": None,
    }


def test_handle_retry_skips_on_404():
    """在线 404 → handle_retry 直接返回 failed，不写 retrying、不排下次重试。"""
    from unittest.mock import MagicMock
    import worker

    conn = MagicMock()
    task = _fake_task()
    err = Exception("在线视频提交失败（HTTP 404）：")

    with _patch_worker_side_effects(worker):
        result = worker.handle_retry(conn, task, err, is_image=False)

    assert result == "failed", "404 应直接 failed，实际=%r" % result
    # 关键：不能出现 status='retrying' 的 UPDATE（否则用户又要白等 5~6 分钟）
    sqls = [c.args[0] if c.args else "" for c in conn.execute.call_args_list]
    assert not any("retrying" in s for s in sqls), \
        "404 仍被排入重试队列：%r" % [s for s in sqls if "retrying" in s]


def test_handle_retry_keeps_on_500():
    """5xx 瞬时错误 → 仍走退避重试（回归保护，别把可恢复的错误也一刀切）。"""
    from unittest.mock import MagicMock
    import worker

    conn = MagicMock()
    task = _fake_task()
    err = Exception("在线视频提交失败（HTTP 500）：internal error")

    with _patch_worker_side_effects(worker):
        result = worker.handle_retry(conn, task, err, is_image=False)

    assert result == "retrying", "5xx 应保留重试，实际=%r" % result


class _patch_worker_side_effects:
    """屏蔽 handle_retry 的外部副作用（DB 落库 / WS 推送 / 退款），只观察重试决策。"""

    def __init__(self, worker_mod):
        self.w = worker_mod
        self.saved = {}

    def __enter__(self):
        w = self.w
        for name in ("_mark_failed", "_mark_image_failed", "notify_failure",
                     "_task_log", "_emit"):
            if hasattr(w, name):
                self.saved[name] = getattr(w, name)
                setattr(w, name, lambda *a, **k: None)
        if hasattr(w, "ws_publish"):
            self.saved["ws_publish"] = w.ws_publish
            w.ws_publish = lambda *a, **k: None
        return self

    def __exit__(self, *exc):
        for name, fn in self.saved.items():
            setattr(self.w, name, fn)
        return False


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS  %s" % name)
            except AssertionError as e:
                failed += 1
                print("FAIL  %s\n      %s" % (name, e))
    print("\n%d 失败" % failed if failed else "\n全部通过")
    sys.exit(1 if failed else 0)
