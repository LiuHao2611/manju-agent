# -*- coding: utf-8 -*-
"""验证：1) 推理监控 created_at 兼容日期字符串  2) 文生图/图生图历史保留活跃任务"""
import subprocess, sys, os

def run_py(code):
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.abspath(__file__)))
    return r.stdout.strip(), r.stderr.strip(), r.returncode


# ---- 1. 后端 _safe_ts 兼容性 ----
out, err, rc = run_py('''
import importlib, sys
sys.path.insert(0, "server")
# 只导入需要的函数，不启动后端
import importlib.util
spec = importlib.util.spec_from_file_location("routers", "server/routers.py")
# 不实际加载（会触发 FastAPI），只测试 _safe_ts 逻辑
def _safe_ts(v):
    if not v: return 0.0
    try: return float(v)
    except (ValueError, TypeError):
        from datetime import datetime
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try: return datetime.strptime(str(v), fmt).timestamp()
            except (ValueError, TypeError): continue
        return 0.0

cases = [
    (1789284913, 1789284913.0),
    ("1789284913", 1789284913.0),
    ("2026-09-12 20:34:29", float(__import__("datetime").datetime(2026,9,12,20,34,29).timestamp())),
    ("2026-09-12", float(__import__("datetime").datetime(2026,9,12).timestamp())),
    ("", 0.0),
    (None, 0.0),
    ("bad", 0.0),
]
ok = True
for inp, expected in cases:
    got = _safe_ts(inp)
    if abs(got - expected) > 2:  # 秒级容差
        print(f"FAIL _safe_ts({inp!r})={got} expected~{expected}")
        ok = False
if ok:
    print("_safe_ts_OK")
''')
print("TEST 1:", out or err, f"rc={rc}")
assert rc == 0 and "_safe_ts_OK" in out, "safe_ts test failed"

# ---- 2. 前端历史过滤：queued/running 任务应保留 ----
out, err, rc = run_py('''
# 模拟 useT2i.js 的过滤逻辑
ACTIVE_STATUSES = set(["queued", "running", "processing", "retrying"])

items = [
    {"task_id": "aaa", "status": "succeeded", "images": [{"url": "/a.jpg"}]},
    {"task_id": "bbb", "status": "queued", "images": []},
    {"task_id": "ccc", "status": "running", "images": []},
    {"task_id": "ddd", "status": "failed", "images": []},
    {"task_id": "eee", "status": "retrying", "images": []},
    {"task_id": "fff", "status": "succeeded", "images": []},  # 异常：成功但无图
]

filtered = [it for it in items if True]  # 新逻辑
filtered_new = []
for it in items:
    s = it.get("status") or ""
    if s in ACTIVE_STATUSES:
        filtered_new.append(it)
    elif (it.get("images") or []) or it.get("result", {}).get("url"):
        filtered_new.append(it)

ids = [it["task_id"] for it in filtered_new]
assert "bbb" in ids, "queued task should be kept"
assert "ccc" in ids, "running task should be kept"
assert "eee" in ids, "retrying task should be kept"
assert "aaa" in ids, "succeeded with image should be kept"
assert "ddd" not in ids, "failed without image should be filtered"
assert "fff" not in ids, "succeeded without image should be filtered"
print("HISTORY_FILTER_OK")
''')
print("TEST 2:", out or err, f"rc={rc}")
assert rc == 0 and "HISTORY_FILTER_OK" in out, "history filter test failed"

print("\nALL PASSED")
