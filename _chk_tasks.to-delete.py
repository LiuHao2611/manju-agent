import sqlite3, json, time
conn = sqlite3.connect('server/_work_snapshot.db')
cur = conn.cursor()

# Find tasks around 13:47 today (timestamp 1789278442 = 2026-09-13 13:47:22)
# Task created_at should be close to that
t13_47 = 1789278442
cur.execute("SELECT task_id,status,progress,created_at,started_at,finished_at,error_message FROM image_tasks WHERE created_at >= ? AND created_at <= ? ORDER BY created_at DESC", (t13_47 - 300, t13_47 + 3600))
rows = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
print(f'TASKS_AROUND_13:47: {len(rows)}')
for r in rows:
    # Truncate long fields
    r['error_message'] = (r.get('error_message') or '')[:120]
    print(json.dumps(r, ensure_ascii=False, default=str))

# Also check: what's the absolute latest task regardless of status?
print('\n--- LATEST 5 TASKS ---')
cur.execute("SELECT task_id,status,progress,created_at,started_at,finished_at FROM image_tasks ORDER BY created_at DESC LIMIT 5")
for r in cur.fetchall():
    d = dict(zip([c[0] for c in cur.description], r))
    print(f'  {d["task_id"][:12]}... status={d["status"]:10} progress={str(d["progress"]):4} created={d["created_at"]} started={d.get("started_at")}')

# Check if ComfyUI has any running prompts
print('\n--- COMFYUI STATUS ---')
try:
    import urllib.request
    req = urllib.request.urlopen('http://127.0.0.1:8188/queue', timeout=5)
    q = json.load(req)
    print(f'  queue_running: {len(q.get("queue_running", []))}')
    print(f'  queue_pending: {len(q.get("queue_pending", []))}')
except Exception as e:
    print(f'  ERROR: {e}')
