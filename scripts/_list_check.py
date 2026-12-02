import sqlite3, json
DB = r"D:\AI\manju_agent\server\_work_snapshot.db"
c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
rows = c.execute("SELECT task_id, params, result FROM image_tasks WHERE source='local' ORDER BY created_at DESC LIMIT 50").fetchall()
i = 0
for r in rows:
    try: p = json.loads(r["params"]) if r["params"] else {}
    except: p = {}
    try: res = json.loads(r["result"]) if r["result"] else {}
    except: res = {}
    is_edit = p.get("kind") == "edit" or p.get("mode") or (res and res.get("mode"))
    has_imgs = bool((res.get("images") or []) or res.get("url"))
    if is_edit and has_imgs:
        src_p = bool(p.get("source_url"))
        src_r = bool(res.get("source_url"))
        print("cell %d: tid=%s src_p=%s src_r=%s" % (i, r["task_id"][:12], src_p, src_r))
        i += 1
        if i >= 6: break