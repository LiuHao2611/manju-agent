# -*- coding: utf-8 -*-
"""当场查运行库 data/manju_app.db 的 modelSettings 完整内容 + settings 表更新时间。"""
import json, sqlite3, os

full = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "manju_app.db"))
print("DB:", full, "exists=", os.path.exists(full))
conn = sqlite3.connect(full)
cur = conn.cursor()
tabs = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print("has settings:", "settings" in tabs)

if "settings" in tabs:
    cols = [r[1] for r in cur.execute("PRAGMA table_info(settings)")]
    print("settings cols:", cols)
    rows = cur.execute("SELECT * FROM settings WHERE key='modelSettings'").fetchall()
    if rows:
        row = rows[0]
        print("keys in row:", [d[0] for d in cur.description])
        # 打印 key 和 value 概要
        for i, d in enumerate(cur.description):
            v = row[i]
            if d[0] == "value":
                try:
                    obj = json.loads(v)
                    print("modelSettings.create  =", json.dumps(obj.get("create"), ensure_ascii=False))
                    print("modelSettings.planning =", json.dumps(obj.get("planning"), ensure_ascii=False))
                    print("modelSettings keys     =", list(obj.keys()))
                except Exception as e:
                    print("value parse err:", repr(e), "raw:", str(v)[:200])
            else:
                print("row.%s = %r" % (d[0], v))
    else:
        print("modelSettings key NOT FOUND")

# 列出所有 settings keys
print("all settings keys:", [r[0] for r in cur.execute("SELECT key FROM settings")])
conn.close()
