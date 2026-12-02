# -*- coding: utf-8 -*-
"""数据分裂修复：把旧库 server/_work_snapshot.db 的独有项目数据合并到新库 data/manju_app.db。

背景：db.py 默认 DB 路径从旧库切到 data/manju_app.db（跨机器可移植），但未迁移旧库数据，
导致旧库 36 个独有项目在新库"不存在"（剧本扩写报 404 项目不存在）。

用法：
  python db_merge_migrate.py            # dry-run：只统计不写库
  python db_merge_migrate.py --apply    # 备份 + 实际迁移 + 机器判定验证
"""
import sqlite3
import sys
import io
import os
import shutil
import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

OLD = r"D:\AI\manju_agent\server\_work_snapshot.db"
NEW = r"D:\AI\manju_agent\data\manju_app.db"

# 目标项目（用户报错当前正在操作的）：剧本扩写 404 的 project_id
TARGET_PROJECT = "1d6ae803-7d0a-42b4-baf5-9ef15ad6cb70"


def _table_cols(conn, tbl):
    # PRAGMA table_info 不接受 schema.table，裸表名默认指向 main schema。
    # 列名加双引号：segments/shots 含 SQLite 保留关键字 index，必须转义。
    return ['"%s"' % r[1] for r in conn.execute("PRAGMA table_info(%s)" % tbl)]


def main():
    apply = "--apply" in sys.argv

    if not os.path.exists(OLD) or not os.path.exists(NEW):
        print("FAIL: 库文件不存在 OLD=%s NEW=%s" % (os.path.exists(OLD), os.path.exists(NEW)))
        return 2

    new = sqlite3.connect(NEW, timeout=30)
    new.execute("PRAGMA foreign_keys=OFF")
    new.execute("ATTACH DATABASE ? AS old", (OLD,))

    # 旧库独有项目（新库缺失）
    only_old = [r[0] for r in new.execute(
        "SELECT project_id FROM old.projects WHERE project_id NOT IN (SELECT project_id FROM main.projects)")]
    print("旧库独有项目（需迁移）: %d 个" % len(only_old))
    if not only_old:
        print("PASS: 无待迁移项目（可能已迁移过，幂等）")
        return 0

    ids = ",".join("'%s'" % p for p in only_old)

    # 迁移步骤（按依赖顺序：父表在前）
    steps = [
        ("projects", "project_id IN (%s)" % ids),
        ("assets", "project_id IN (%s)" % ids),
        ("segments", "project_id IN (%s)" % ids),
        ("memoirs", "project_id IN (%s)" % ids),
        ("decisions", "project_id IN (%s)" % ids),
        ("style_anchors", "project_id IN (%s)" % ids),
        ("asset_ref_tasks", "project_id IN (%s)" % ids),
        ("lora_train_tasks", "project_id IN (%s)" % ids),
        # 级联子表
        ("shots", "segment_id IN (SELECT segment_id FROM old.segments WHERE project_id IN (%s))" % ids),
        ("generation_tasks", "segment_id IN (SELECT segment_id FROM old.segments WHERE project_id IN (%s))" % ids),
        ("generation_logs", "task_id IN (SELECT task_id FROM old.generation_tasks WHERE segment_id IN (SELECT segment_id FROM old.segments WHERE project_id IN (%s)))" % ids),
        ("asset_stages", "asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
        ("asset_poses", "asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
        ("asset_reference_set", "asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
        ("identity_card", "asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
        ("standard_portrait", "asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
        ("segment_asset_refs", "segment_id IN (SELECT segment_id FROM old.segments WHERE project_id IN (%(ids)s)) OR asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%(ids)s))" % {"ids": ids}),
        ("memoir_chapters", "memoir_id IN (SELECT memoir_id FROM old.memoirs WHERE project_id IN (%s))" % ids),
        ("memoir_tasks", "memoir_id IN (SELECT memoir_id FROM old.memoirs WHERE project_id IN (%s))" % ids),
        ("memoir_fact_anchors", "memoir_id IN (SELECT memoir_id FROM old.memoirs WHERE project_id IN (%s))" % ids),
        ("lora_models", "associated_asset_id IN (SELECT asset_id FROM old.assets WHERE project_id IN (%s))" % ids),
    ]

    # dry-run 统计
    print("\n== %s 各表待迁移行数 ==%s" % ("[DRY-RUN]", "" if apply else ""))
    total = 0
    for tbl, cond in steps:
        n = new.execute("SELECT COUNT(*) FROM old.%s WHERE %s" % (tbl, cond)).fetchone()[0]
        total += n
        print("  %-24s %d 行" % (tbl, n))
    print("  合计 %d 行" % total)

    if not apply:
        print("\n（dry-run 模式，未写库。加 --apply 执行真实迁移）")
        return 0

    # 备份
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for f in (NEW, OLD):
        shutil.copy2(f, f + ".bak_" + ts)
    print("\n已备份 -> %s.bak_%s" % (NEW, ts))

    # 实际迁移
    print("\n== 执行迁移 ==")
    try:
        for tbl, cond in steps:
            cols = _table_cols(new, tbl)
            colstr = ",".join(cols)
            sql = ("INSERT OR IGNORE INTO main.%s (%s) SELECT %s FROM old.%s WHERE %s"
                   % (tbl, colstr, colstr, tbl, cond))
            cur = new.execute(sql)
            print("  %-24s +%d 行" % (tbl, cur.rowcount))
        new.commit()
    except Exception as e:
        new.rollback()
        print("FAIL: 迁移异常 %r" % e)
        return 2
    finally:
        new.close()

    # 机器判定验证
    print("\n== 验证 ==")
    chk = sqlite3.connect(NEW)
    chk.row_factory = sqlite3.Row
    cnt = chk.execute("SELECT COUNT(*) FROM projects WHERE project_id IN (%s)" % ids).fetchone()[0]
    print("迁移后新库含独有项目数 = %d（期望 %d）" % (cnt, len(only_old)))

    # 目标项目 1d6ae803 的完整性
    t = chk.execute("SELECT name, detailed_story FROM projects WHERE project_id=?", (TARGET_PROJECT,)).fetchone()
    ok = True
    if not t:
        print("FAIL: 目标项目 %s 迁移后仍不存在" % TARGET_PROJECT)
        ok = False
    else:
        print("目标项目存在: name=%s detailed_story_len=%s" % (
            t["name"], (len(t["detailed_story"]) if t["detailed_story"] else 0)))
        # 对比旧库的关联数据量
        old = sqlite3.connect(OLD)
        for tbl, cond_col, ref_col in [("segments", "project_id", "segment_id"),
                                        ("shots", None, None)]:
            pass
        old_n_seg = old.execute("SELECT COUNT(*) FROM segments WHERE project_id=?", (TARGET_PROJECT,)).fetchone()[0]
        old_n_shot = old.execute(
            "SELECT COUNT(*) FROM shots WHERE segment_id IN (SELECT segment_id FROM segments WHERE project_id=?)",
            (TARGET_PROJECT,)).fetchone()[0]
        old.close()
        new_n_seg = chk.execute("SELECT COUNT(*) FROM segments WHERE project_id=?", (TARGET_PROJECT,)).fetchone()[0]
        new_n_shot = chk.execute(
            "SELECT COUNT(*) FROM shots WHERE segment_id IN (SELECT segment_id FROM segments WHERE project_id=?)",
            (TARGET_PROJECT,)).fetchone()[0]
        print("segments: 旧库=%d 新库=%d" % (old_n_seg, new_n_seg))
        print("shots:    旧库=%d 新库=%d" % (old_n_shot, new_n_shot))
        if new_n_seg != old_n_seg or new_n_shot != old_n_shot:
            print("FAIL: 关联数据量不一致")
            ok = False

    chk.close()

    assert cnt == len(only_old), "独有项目迁移数量不符"
    assert ok, "目标项目迁移验证失败"
    print("\nPASS: 迁移完成，%d 个旧库独有项目已并入新库，目标项目 %s 数据完整" % (len(only_old), TARGET_PROJECT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
