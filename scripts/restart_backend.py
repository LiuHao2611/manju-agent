# -*- coding: utf-8 -*-
"""重启 manju 后端 7788（按 memory 70058737 红线）"""
import os, sys, time, subprocess

# 1) 找老 PID：优先 run/backend.pid；找不到就用 7788 端口
import socket
pid_file = r'D:\AI\manju_agent\run\backend.pid'
old_pid = None
try:
    with open(pid_file, encoding='utf-8') as f:
        old_pid = int((f.read() or '').strip() or '0')
except Exception:
    pass

# 端口探测兜底
try:
    out = subprocess.check_output(
        ['powershell', '-NoProfile', '-Command',
         "Get-NetTCPConnection -LocalPort 7788 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess"],
        text=True,
    ).strip()
    if out.isdigit():
        port_pid = int(out)
        if old_pid != port_pid:
            print(f'[warn] pid file={old_pid} but 7788 owned by {port_pid}, killing both')
            old_pid = port_pid
except Exception as e:
    print(f'[warn] port probe failed: {e}')

# 2) 杀进程（taskkill /F /T 杀进程树，避免 main.py 拉起的子进程残留）
if old_pid:
    try:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(old_pid)],
                       capture_output=True, timeout=10)
        print(f'[ok] killed pid={old_pid}')
    except Exception as e:
        print(f'[warn] kill failed: {e}')

# 3) 等端口释放
for _ in range(10):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        if s.connect_ex(('127.0.0.1', 7788)) != 0:
            print('[ok] 7788 released')
            break
    finally:
        s.close()
    time.sleep(0.5)

# 4) 清 pyc
for pyc in [
    r'D:\AI\manju_agent\server\__pycache__\ai_local.cpython-313.pyc',
    r'D:\AI\manju_agent\server\__pycache__\routers.cpython-313.pyc',
]:
    try:
        os.remove(pyc)
        print(f'[ok] removed {os.path.basename(pyc)}')
    except FileNotFoundError:
        pass

# 5) 启动新进程（显式 MANJU_DB_PATH 指向活跃库 _work_snapshot.db）
env = os.environ.copy()
env['MANJU_DB_PATH'] = r'D:\AI\manju_agent\server\_work_snapshot.db'
out_f = open(r'D:\AI\manju_agent\run\backend.out', 'wb')
err_f = open(r'D:\AI\manju_agent\run\backend.err', 'wb')
p = subprocess.Popen(
    [r'D:\AI\manju_agent\server\.venv\Scripts\python.exe', 'main.py'],
    cwd=r'D:\AI\manju_agent\server',
    stdout=out_f, stderr=err_f,
    env=env,
    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
)
with open(pid_file, 'w', encoding='utf-8') as f:
    f.write(str(p.pid))
print(f'[ok] started new backend pid={p.pid}')

# 6) 等启动 + 探测 7788
time.sleep(4)
for _ in range(20):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        if s.connect_ex(('127.0.0.1', 7788)) == 0:
            print('[ok] 7788 LISTENING')
            sys.exit(0)
    finally:
        s.close()
    time.sleep(0.5)

print('[FAIL] 7788 not listening after 14s')
sys.exit(2)