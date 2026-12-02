import sqlite3
conn = sqlite3.connect('canvas.db')
cur = conn.cursor()
tabs = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print('TABLES:', tabs)
