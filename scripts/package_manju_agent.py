#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
打包 manju_agent 整树为 zip（镜像现有 manju_agent_new260815.zip 的范围）。

- 作用域：D:/AI/manju_agent 整个目录（含 node_modules / .tmp / .git / .pyc / 模型文件等），
  与既有交付包保持一致 —— 这是「重新打一下压缩包」的默认语义（全量快照）。
- 压缩策略：文本类（py/js/ts/...）走 deflate；已压缩二进制（png/onnx/pb/pak/...）走 store，
  兼顾体积与速度。
- 归档根目录名：manju_agent/（与旧包一致，解压即得到 manju_agent/ 目录）。

用法：
  python scripts/package_manju_agent.py [--out D:/AI/manju_agent_new260817.zip] [--root D:/AI/manju_agent]
"""
import os
import sys
import zipfile
import argparse
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))  # 项目根（manju_agent）
OUT_DEFAULT = os.path.abspath(os.path.join(ROOT, "..", "manju_agent_new260817.zip"))

# 已压缩 / 体积大且压缩收益低 -> 直接 store
STORE_EXT = {
    "png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "svg",
    "onnx", "pb", "pt", "pth", "ckpt", "safetensors", "gguf",
    "pak", "zip", "7z", "gz", "tgz", "rar", "tar",
    "mp4", "webm", "mov", "mp3", "wav", "ogg",
    "woff", "woff2", "ttf", "otf", "eot",
    "db", "sqlite", "sqlite3",
    "bin", "dll", "exe", "so", "dylib", "pyd", "node",
}

TEXT_EXT = {
    "py", "pyi", "js", "ts", "tsx", "jsx", "mjs", "cjs", "vue", "html",
    "htm", "css", "scss", "less", "json", "md", "txt", "yml", "yaml",
    "toml", "ini", "cfg", "sh", "bat", "ps1", "log", "xml", "csv",
    "env", "gitignore", "dockerignore",
}


def classify(ext: str) -> int:
    e = ext.lower().lstrip(".")
    if e in STORE_EXT:
        return zipfile.ZIP_STORED
    if e in TEXT_EXT:
        return zipfile.ZIP_DEFLATED
    # 未知扩展名：默认 deflate（多数源码/小文本仍值得压）
    return zipfile.ZIP_DEFLATED


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument(
        "--exclude",
        default="",
        help="逗号分隔的目录名（按 basename 匹配，任意层级均跳过），如 .git,.tmp,outputs,dist",
    )
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    EXCLUDE = {x.strip() for x in args.exclude.split(",") if x.strip()}

    t0 = time.time()
    n_files = 0
    n_store = 0
    n_deflate = 0
    raw_bytes = 0
    skipped = 0

    print(f"[pack] root   = {root}")
    print(f"[pack] out    = {out}")
    if EXCLUDE:
        print(f"[pack] exclude= {sorted(EXCLUDE)}")

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, dirnames, filenames in os.walk(root):
            if EXCLUDE:
                # 原地剪枝：被排除的目录不再遍历（任意层级）
                if any(d in EXCLUDE for d in dirnames):
                    dirnames[:] = [d for d in dirnames if d not in EXCLUDE]
            # 保持目录顺序稳定
            dirnames.sort()
            filenames.sort()
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                try:
                    if not os.path.isfile(fp) or os.path.islink(fp):
                        skipped += 1
                        continue
                    size = os.path.getsize(fp)
                except OSError:
                    skipped += 1
                    continue
                rel = os.path.relpath(fp, os.path.dirname(root))  # -> manju_agent/...
                arcname = rel.replace(os.sep, "/")
                ext = fn.rsplit(".", 1)[-1] if "." in fn else ""
                method = classify(ext)
                try:
                    with open(fp, "rb") as fh:
                        data = fh.read()
                    zf.writestr(zipfile.ZipInfo(arcname), data, compress_type=method)
                except OSError as e:
                    skipped += 1
                    continue
                n_files += 1
                raw_bytes += size
                if method == zipfile.ZIP_STORED:
                    n_store += 1
                else:
                    n_deflate += 1
                if n_files % 2000 == 0:
                    el = time.time() - t0
                    print(f"[pack] {n_files:6d} files | raw {raw_bytes/1e9:.2f}GB | {el:.0f}s", flush=True)

    el = time.time() - t0
    zsize = os.path.getsize(out)
    print("=" * 60)
    print(f"[pack] DONE in {el:.0f}s")
    print(f"[pack] files zipped : {n_files} (store={n_store}, deflate={n_deflate}, skipped={skipped})")
    print(f"[pack] raw size     : {raw_bytes/1e9:.3f} GB")
    print(f"[pack] zip size     : {zsize/1e9:.3f} GB")
    print(f"[pack] output       : {out}")


if __name__ == "__main__":
    main()
