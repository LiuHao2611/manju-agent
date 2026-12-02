# -*- coding: utf-8 -*-
"""诊断：1) 磁盘 ai_local 是否含 expand_story 且可 import；2) 后端进程启动时间 vs ai_local 修改时间。"""
import os, sys, subprocess, time

SERVER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SERVER)
os.environ.setdefault("MANJU_DB_PATH", os.path.abspath(os.path.join(SERVER, "..", "data", "manju_app.db")))

# 1) import 检查
try:
    import ai_local
    print("IMPORT ai_local OK")
    print("has expand_story:", hasattr(ai_local, "expand_story"))
    print("has _call_online_llm:", hasattr(ai_local, "_call_online_llm"))
    print("has ollama_chat:", hasattr(ai_local, "ollama_chat"))
    if hasattr(ai_local, "expand_story"):
        cfg = ai_local._get_llm_model_config("create")
        print("create provider:", cfg.get("provider"), "model:", cfg.get("model"))
except Exception as e:
    print("IMPORT ai_local FAIL:", repr(e))

# 2) ai_local.py 修改时间 + 后端进程启动时间
print()
print("ai_local.py mtime:", time.ctime(os.path.getmtime(os.path.join(SERVER, "ai_local.py"))))

def ps(cmd):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
    return (r.stdout or "").strip()

pid = ps("(Get-NetTCPConnection -LocalPort 7788 -State Listen | Select-Object -First 1).OwningProcess")
print("LISTEN_PID:", pid)
if pid and pid.isdigit():
    info = ps("(Get-CimInstance Win32_Process -Filter 'ProcessId=" + pid + "') | Select-Object ProcessId,CreationDate | Format-List | Out-String")
    print("PROC_INFO:", info)
    cmd = ps("(Get-CimInstance Win32_Process -Filter 'ProcessId=" + pid + "').CommandLine")
    print("PROC_CMD:", cmd)
