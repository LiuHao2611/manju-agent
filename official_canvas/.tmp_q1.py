import sqlite3, json
conn = sqlite3.connect('canvas.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
# 该项目最近的会话
rows = cur.execute("SELECT * FROM agent_conversations WHERE project_id=? ORDER BY id DESC LIMIT 3", ("360946133116448768",)).fetchall()
print("convs:", [(dict(r)) for r in rows])
