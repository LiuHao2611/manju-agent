"""以「脱离会话」的方式启动前后端。

为什么需要它：launcher.py 用普通子进程启动，进程挂在调用方（终端/agent 会话）
的作业对象里，会话一结束就被一起回收 —— 表现为「过一会儿页面就打不开了，
提示后端没在跑」。本脚本用 DETACHED_PROCESS，进程不属于当前控制台作业，
关掉终端后服务仍在。

用法：python tools/start-detached.py
日志：logs/backend.out.log / logs/frontend.out.log
"""
# 关键：DETACHED_PROCESS 让进程独立于当前会话；NO_WINDOW 不弹黑框。
import os, subprocess, time, sys

PY = r"D:/AI/manju_agent/server/.venv/Scripts/python.exe"
ROOT = r"D:/AI/manju_agent"
DETACHED = 0x00000008
NO_WINDOW = 0x08000000

env = dict(os.environ)
env["MANJU_DB_PATH"] = os.path.join(ROOT, "server", "_work_snapshot.db")
env["MANJU_LOG_DIR"] = os.path.join(ROOT, "logs")
os.makedirs(env["MANJU_LOG_DIR"], exist_ok=True)

def spawn(name, cwd, args):
    log = open(os.path.join(env["MANJU_LOG_DIR"], name + ".out.log"), "a", encoding="utf-8", errors="ignore")
    p = subprocess.Popen([PY] + args, cwd=cwd, env=env,
                         stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT,
                         creationflags=DETACHED | NO_WINDOW, close_fds=True)
    print("spawn", name, "pid", p.pid)
    return p

spawn("backend", os.path.join(ROOT, "server"), ["main.py"])
time.sleep(14)
spawn("frontend", ROOT, ["web_app.py"])
