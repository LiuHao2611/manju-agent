import sqlite3, json

for label, path in [
    ("_work_snapshot", "D:/AI/manju_agent/server/_work_snapshot.db"),
    ("manju_app", "D:/AI/manju_agent/data/manju_app.db"),
    ("server/app.db", "D:/AI/manju_agent/server/app.db"),
    ("server/manju.db", "D:/AI/manju_agent/server/manju.db"),
    ("server/app_verify.db", "D:/AI/manju_agent/server/app_verify.db"),
]:
    try:
        c = sqlite3.connect(path)
        r = c.execute("select value from settings where key=?", ("modelSettings",)).fetchone()
        print("=" * 60)
        print(label, "=>", path)
        if r:
            try:
                d = json.loads(r[0])
                print(json.dumps(d, ensure_ascii=False, indent=2))
            except Exception:
                print(r[0])
        else:
            print("NO_KEY modelSettings")
        c.close()
    except Exception as e:
        print("=" * 60)
        print(label, "=>", path, "ERR:", e)
