# -*- coding: utf-8 -*-
"""worker 监督线程回归测试：gen-worker 死亡自动重建 / 阻塞仅告警。

铁律：机器判定（assert + 非零退出），不靠人工读日志。
注意：本测试 monkeypatch worker.recover 为 no-op，避免触及真实库（防止把正在跑的任务复位为 queued）。
"""
import threading
import time

import worker


def _spawn_dead_thread():
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t  # 已结束 → is_alive() == False


def test_supervisor_restarts_dead_worker():
    # 安排：当前 worker 是一个"已死"的线程
    dead = _spawn_dead_thread()
    assert not dead.is_alive()
    worker._worker_thread = dead
    worker._worker_last_beat = time.time()

    # 屏蔽 recover 的 DB 副作用
    original_recover = worker.recover
    worker.recover = lambda: None

    stop = threading.Event()
    worker._stop_event = stop  # 未设置 → 监督线程运行

    try:
        sup = threading.Thread(target=worker._supervisor_loop, daemon=True)
        sup.start()
        # 监督线程每 _SUPERVISOR_INTERVAL(10s) 检查一次；轮询等待重建
        ok = False
        for _ in range(40):  # 最多 ~20s
            cur = worker._worker_thread
            if cur is not dead and cur is not None and cur.is_alive():
                ok = True
                break
            time.sleep(0.5)
        assert ok, "supervisor 未能在超时内重建 gen-worker 线程"
    finally:
        stop.set()           # 停止监督线程
        worker.recover = original_recover
        worker._stop_event = threading.Event()
        time.sleep(0.2)


def test_supervisor_noop_when_worker_alive():
    # 安排：worker 存活 → 监督线程不应重建（保持同一对象）
    live = threading.Thread(target=lambda: time.sleep(5), daemon=True)
    live.start()
    worker._worker_thread = live
    worker._worker_last_beat = time.time()  # 心跳新鲜 → 不告警

    original_recover = worker.recover
    worker.recover = lambda: None
    stop = threading.Event()
    worker._stop_event = stop
    try:
        sup = threading.Thread(target=worker._supervisor_loop, daemon=True)
        sup.start()
        time.sleep(1.0)  # 至少一个检查周期
        assert worker._worker_thread is live, "worker 存活时不应被重建"
    finally:
        stop.set()
        worker.recover = original_recover
        worker._stop_event = threading.Event()
        live.join(timeout=0.2)


def test_supervisor_alive_but_stale_beat_no_rebuild():
    # 安排：worker 存活但心跳陈旧 → 仅告警，不重建
    live = threading.Thread(target=lambda: time.sleep(5), daemon=True)
    live.start()
    worker._worker_thread = live
    worker._worker_last_beat = time.time() - (worker._WORKER_STALE_SECS + 10)

    original_recover = worker.recover
    worker.recover = lambda: None
    stop = threading.Event()
    worker._stop_event = stop
    try:
        sup = threading.Thread(target=worker._supervisor_loop, daemon=True)
        sup.start()
        time.sleep(1.0)
        assert worker._worker_thread is live, "心跳陈旧不应触发重建（Python 无法杀线程）"
    finally:
        stop.set()
        worker.recover = original_recover
        worker._stop_event = threading.Event()
        live.join(timeout=0.2)


def test_supervisor_when_worker_none():
    worker._worker_thread = None
    worker._worker_last_beat = None
    original_recover = worker.recover
    worker.recover = lambda: None
    stop = threading.Event()
    worker._stop_event = stop
    try:
        sup = threading.Thread(target=worker._supervisor_loop, daemon=True)
        sup.start()
        ok = False
        for _ in range(40):
            cur = worker._worker_thread
            if cur is not None and cur.is_alive():
                ok = True
                break
            time.sleep(0.5)
        assert ok, "worker 为 None 时应被监督线程创建并启动"
    finally:
        stop.set()
        worker.recover = original_recover
        worker._stop_event = threading.Event()
        time.sleep(0.2)


if __name__ == "__main__":
    test_supervisor_restarts_dead_worker()
    test_supervisor_noop_when_worker_alive()
    test_supervisor_alive_but_stale_beat_no_rebuild()
    test_supervisor_when_worker_none()
    print("WORKER_SUPERVISOR_OK")
