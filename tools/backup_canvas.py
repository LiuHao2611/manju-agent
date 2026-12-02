# -*- coding: utf-8 -*-
"""自由画布(8765)数据备份：canvas.db + outputs + 请求日志 + local_server.py + docs
用法: python tools/backup_canvas.py [输出目录]
产物: D:\\AI\\backups\\canvas_<时间戳>.zip（绝不写 C 盘）"""
import os, sys, zipfile, datetime, shutil, tempfile

CANVAS_ROOT = r"D:\AI\manju_agent\official_canvas"
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else r"D:\AI\backups"
os.makedirs(OUT_DIR, exist_ok=True)
stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
zip_path = os.path.join(OUT_DIR, "canvas_%s.zip" % stamp)
tmp = tempfile.mkdtemp(prefix="canvas_bak_")

items = [
    ("canvas.db", "canvas.db"),
    ("request_log.jsonl", "request_log.jsonl"),
    ("local_server.py", "local_server.py"),
    ("outputs", "outputs"),
    ("docs", "docs"),
]
try:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for src, dst in items:
            sp = os.path.join(CANVAS_ROOT, src)
            if not os.path.exists(sp):
                print("skip(不存在):", src)
                continue
            if os.path.isdir(sp):
                for root, dirs, files in os.walk(sp):
                    for f in files:
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, CANVAS_ROOT)
                        zf.write(full, rel)
                print("dir:", src)
            else:
                zf.write(sp, os.path.join(dst))
                print("file:", src)
    size_mb = os.path.getsize(zip_path) / 1048576.0
    print("OK: %s (%.2f MB)" % (zip_path, size_mb))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
