# -*- coding: utf-8 -*-
"""文生图「回收站」前端接线机器判定。

不依赖运行中的服务，只校验静态产物与源码是否完整接上了回收站：
1. 源码 useT2i.js 已导入 t2iTrash/t2iDelete/t2iBatchDelete/t2iRestore 并实现 loadTrash/restoreItem/batchDelete。
2. 组件 T2iResultsPanel.vue 出现「回收站」页签与「批量管理/删除选中/复用参数/恢复」交互。
3. 已构建产物（frontend/dist/assets 最新 index-*.js）包含这些标记（说明 build 已生效）。

用法：python scripts/verify_t2i_trash_ui.py
"""
import os
import sys
import glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SRC = os.path.join(ROOT, "src", "modules", "t2i", "composables", "useT2i.js")
VUE = os.path.join(ROOT, "src", "modules", "t2i", "components", "T2iResultsPanel.vue")

FAILS = []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print("%s %s %s" % (tag, name, detail))
    if not cond:
        FAILS.append(name)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


# ---- 源码接线 ----
js = read(SRC)
check("useT2i.import.trash", "t2iTrash" in js and "t2iDelete" in js
      and "t2iBatchDelete" in js and "t2iRestore" in js)
check("useT2i.loadTrash", "function loadTrash" in js)
check("useT2i.restoreItem", "function restoreItem" in js)
check("useT2i.batchDelete", "function batchDelete" in js)
check("useT2i.historyTab.trash", "'trash'" in js or '"trash"' in js)

vue = read(VUE)
check("panel.tab.trash", "回收站" in vue)
check("panel.batch", "批量管理" in vue and "删除选中" in vue)
check("panel.restore", "restoreItem" in vue and "恢复" in vue)
check("panel.reuse", "复用参数" in vue)
check("panel.pager", "loadHistory(historyPage" in vue and "loadTrash(trashPage" in vue)

# ---- 构建产物 ----
assets = sorted(glob.glob(os.path.join(ROOT, "frontend", "dist", "assets", "index-*.js")),
                key=os.path.getmtime, reverse=True)
check("bundle.exists", bool(assets), "found=%d" % len(assets))
if assets:
    bundle = read(assets[0])
    markers = ["回收站", "批量管理", "删除选中", "已恢复", "已移入回收站",
               "复用参数", "删除于", "batch-delete", "/restore"]
    miss = [m for m in markers if m not in bundle]
    check("bundle.markers", not miss, "missing=%r" % miss)

print("-" * 60)
if FAILS:
    print("RESULT: FAIL (%d 项不通过)" % len(FAILS))
    sys.exit(1)
print("RESULT: PASS（文生图回收站前端接线完整，构建产物已包含）")
sys.exit(0)
