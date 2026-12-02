import sqlite3, json
conn = sqlite3.connect('canvas.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
# 最近30条消息（按时间倒序）
rows = cur.execute("SELECT id, conversation_id, role, message_type, substr(content,1,80) AS c, ctime FROM agent_messages ORDER BY id DESC LIMIT 40").fetchall()
for r in rows:
    print(dict(r))
