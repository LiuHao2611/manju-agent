"""清理上一轮回归测试种进 image_tasks 的重复种子（仅删 result 指向测试图 edit_2de761ef82a7.png 的条目，保留用户真实历史）。"""
import sqlite3

DB = r"D:\AI\manju_agent\server\_work_snapshot.db"
TEST_IMG = "edit_2de761ef82a7.png"

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

before = c.execute("SELECT COUNT(*) FROM image_tasks WHERE deleted_at IS NULL").fetchone()[0]
rows = c.execute(
    "SELECT task_id, prompt, created_at FROM image_tasks WHERE result LIKE ?",
    (f"%{TEST_IMG}%",),
).fetchall()
print("待删除测试污染条数:", len(rows))
for r in rows:
    print("  del", r["task_id"][:12], "|", r["prompt"], "|", r["created_at"])

n = c.execute("DELETE FROM image_tasks WHERE result LIKE ?", (f"%{TEST_IMG}%",)).rowcount
c.commit()
after = c.execute("SELECT COUNT(*) FROM image_tasks WHERE deleted_at IS NULL").fetchone()[0]
print(f"已删除 {n} 条 | 删除前 {before} → 删除后 {after}（真实历史已保留）")
c.close()
