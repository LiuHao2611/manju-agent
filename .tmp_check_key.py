import sqlite3, json

DB = r"D:\AI\manju_agent\data\manju_app.db"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
rows = c.execute("SELECT key, value FROM settings").fetchall()
print("settings rows:", [r["key"] for r in rows])
for r in rows:
    v = r["value"]
    if v and "ark-" in str(v):
        print("ROW key=%s contains ark-" % r["key"])
        try:
            obj = json.loads(v)
            vid = obj.get("video", {}).get("online", {})
            k = vid.get("apiKey", "")
            print("  video.online.apiKey len=%d  starts=%s  ends=%s" % (len(k), k[:8], k[-6:] if k else ""))
            print("  video.online.model=", vid.get("model"))
            print("  video.online.baseUrl=", vid.get("baseUrl"))
            vps = vid.get("onlineProviders") or []
            for p in vps:
                print("  VP %s keylen=%d" % (p.get("name"), len(p.get("apiKey", "") or "")))
        except Exception as e:
            print("  parse err", e)
