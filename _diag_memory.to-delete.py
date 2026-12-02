import sqlite3
db = r"d:\AI\manju_agent\server\_work_snapshot.db"
c = sqlite3.connect(db)
print("--- recent creative_sessions ---")
for row in c.execute(
    "SELECT session_id, status, title, datetime(updated_at,'unixepoch','localtime') "
    "FROM creative_sessions ORDER BY updated_at DESC LIMIT 8"):
    print(row)
print("--- core memory blocks (recent) ---")
for row in c.execute(
    "SELECT block_id, source, datetime(updated_at,'unixepoch','localtime'), "
    "substr(content,1,24) FROM creative_core_memory ORDER BY updated_at DESC LIMIT 8"):
    print(row)
c.close()
