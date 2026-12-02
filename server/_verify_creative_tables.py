"""临时：验证创意工坊三张新表已建（幂等）。用完即删。"""
import os
import sys

SERVER = r"D:\AI\manju_agent\server"
os.chdir(SERVER)
sys.path.insert(0, SERVER)

import db  # noqa: E402

db.init_db()
c = db.get_conn()
rows = c.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'creative%'"
).fetchall()
print("CREATIVE TABLES:", [r[0] for r in rows])
for t in ("creative_hooks", "creative_lexicon_pending", "creative_adoptions"):
    cols = [r[1] for r in c.execute("PRAGMA table_info(%s)" % t).fetchall()]
    print("  %-28s -> %s" % (t, cols))
c.close()
