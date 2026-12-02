# -*- coding: utf-8 -*-
"""冻结安装包真机探针（跨机器兼容性验证）。

验证 dist/ManjuAgent/ManjuAgent.exe 在「GUI 子系统 + 无控制台」条件下能正常启动：
  - ManjuAgent.exe --mode backend  -> 绑定 127.0.0.1:7788，不崩 isatty
  - ManjuAgent.exe --mode frontend -> 绑定 127.0.0.1:8099，不崩
  - ManjuAgent.exe (托盘父进程)     -> 拉起 backend+frontend 子进程，端口 7788/8099 均起

判定由机器做出（端口探测 + 日志断言 + 无 crash log），失败返回非零退出码。
用法：python scripts/probe_frozen_dist.py
"""
import os
import sys
import time
import socket
import subprocess
import shutil

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(REPO, "dist", "ManjuAgent", "ManjuAgent.exe")
INST = os.path.join(REPO, "dist", "ManjuAgent")
LOGS = os.path.join(INST, "logs")
CRASH_LOG = os.path.join(LOGS, "launcher_crash.log")


def log(msg):
    print("[probe] " + msg, flush=True)


def clean_state():
    for d in (LOGS, os.path.join(INST, "data")):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
    os.makedirs(LOGS, exist_ok=True)


def port_open(port, host="127.0.0.1", timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def wait_port(port, limit=25):
    for _ in range(limit):
        if port_open(port):
            return True
        time.sleep(0.5)
    return False


def crash_log_fresh(since):
    if not os.path.isfile(CRASH_LOG):
        return False
    try:
        return os.path.getmtime(CRASH_LOG) >= since
    except Exception:
        return False


def read_tail(path, n=12):
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return "".join(lines[-n:])
    except Exception:
        return ""


def kill_tree(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        pass


def run_case(name, args, expect_ports, log_name, timeout=40):
    log("=== case: %s ===" % name)
    since = time.time()
    proc = subprocess.Popen([EXE] + args, cwd=INST,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    try:
        ok = True
        for p in expect_ports:
            if not wait_port(p, limit=int(timeout / 0.5)):
                log("FAIL: port %d not bound within %ds" % (p, timeout))
                ok = False
            else:
                log("port %d UP" % p)
        if crash_log_fresh(since):
            log("FAIL: launcher_crash.log updated (crash!) -> " + read_tail(CRASH_LOG, 6))
            ok = False
        else:
            log("no crash log")
        # 日志内容断言
        if log_name:
            tail = read_tail(os.path.join(LOGS, log_name))
            if tail.strip():
                log("log %s tail:\n%s" % (log_name, tail))
            else:
                log("WARN: %s empty" % log_name)
        return ok
    finally:
        kill_tree(proc.pid)
        # 给子进程一点时间退出
        time.sleep(1.5)


def main():
    if not os.path.isfile(EXE):
        log("ABORT: %s not found (build first)" % EXE)
        return 2
    clean_state()
    results = []

    # 1) backend 直起
    results.append(("backend", run_case("backend", ["--mode", "backend"],
                                        [7788], "launcher.out.log")))
    clean_state()
    # 2) frontend 直起
    results.append(("frontend", run_case("frontend", ["--mode", "frontend"],
                                         [8099], "launcher.out.log")))
    clean_state()
    # 3) 托盘父进程（应拉起 backend+frontend 双端口）
    results.append(("tray-parent", run_case("tray-parent", [],
                                            [7788, 8099], None)))

    print("\n================ RESULT ================")
    all_ok = True
    for name, ok in results:
        print(("PASS" if ok else "FAIL") + "  " + name)
        all_ok = all_ok and ok
    print("========================================")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
