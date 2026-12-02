import sqlite3, json
conn = sqlite3.connect('server/_work_snapshot.db')
cur = conn.cursor()
cur.execute("SELECT status,progress,progress_msg,progress_detail,error_message,started_at,finished_at FROM image_tasks WHERE task_id LIKE '8caeb229%'")
r = cur.fetchone()
cols = [c[0] for c in cur.description]
for c, v in zip(cols, r):
    s = str(v)
    if len(s) > 300:
        s = s[:300] + '...'
    print(f'{c}: {s}')
conn.close()
