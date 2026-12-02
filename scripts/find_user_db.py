import sqlite3
# 看看用户的任务 dfb94bf0 在哪个 DB
USER_TID = "dfb94bf0-e4cf-40c8-b2ea-1326964a309a.png".replace(".png", "")  # not exact but try variants
# 实际我们已知 task_id 在 api 返回里是 dfb94bf0-e4cf-40c8-b2ea-1326964a309a
USER_TID = "dfb94bf0-e4cf-40c8-b2ea-1326964a309a"
for path in [
    r"D:\AI\manju_agent\data\manju_app.db",
    r"D:\AI\manju_agent\server\_work_snapshot.db",
    r"D:\AI\manju_agent\data\manju.db",
    r"D:\AI\manju_agent\server\manju.db",
]:
    try:
        c = sqlite3.connect(path)
        r = c.execute("SELECT task_id, created_at FROM image_tasks WHERE task_id LIKE 'dfb94bf0%' LIMIT 1").fetchone()
        n = c.execute("SELECT COUNT(*) FROM image_tasks WHERE source='local'").fetchone()[0]
        print(f"{path}: has_user={bool(r)} local_count={n}")
        c.close()
    except Exception as e:
        print(f"{path}: ERR {e}")