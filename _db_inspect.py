"""直接查 DB 看现有项目 id"""
import sqlite3
conn = sqlite3.connect(r"D:\AI\manju_agent\data\manju_app.db")
cur = conn.cursor()
try:
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='projects'")
    if not cur.fetchone():
        # 试 main.db
        conn.close()
        conn = sqlite3.connect(r"D:\AI\manju_agent\data\manju.db")
        cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cur.fetchall()]
    print("tables:", tables[:30])
    for tname in ['projects', 'segments', 'shots']:
        if tname in tables:
            cur.execute(f"SELECT * FROM {tname} LIMIT 3")
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            print(f"\n=== {tname} ===")
            print("cols:", cols)
            for r in rows:
                print(r[:8])
finally:
    conn.close()
