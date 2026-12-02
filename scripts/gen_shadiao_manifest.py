# -*- coding: utf-8 -*-
"""沙雕动画 · manifest 权威文件生成器（设计文档 §5.1）。
流程：node 动态 import src/data/shadiaoAssets.js（ESM 数据源）→ JSON.stringify
→ 组装 manifest.json 写入 frontend/public/shadiao-assets/manifest.json。
用法：python scripts/gen_shadiao_manifest.py
"""
import io, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "data" / "shadiaoAssets.js"
OUT = ROOT / "frontend" / "public" / "shadiao-assets" / "manifest.json"

CODE = (
    "import('" + SRC.as_uri() + "').then(m=>{"
    "const a=m.SHADIAO_ASSETS,c=m.SHADIAO_CATEGORIES;"
    "process.stdout.write(JSON.stringify({assets:a,cats:c}))"
    "}).catch(e=>{console.error('ERR',e.message);process.exit(1)})"
)

def main():
    r = subprocess.run(["node", "--input-type=module", "-e", CODE],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("NODE FAIL:", r.stderr[:500]); sys.exit(1)
    data = json.loads(r.stdout)
    payload = {
        "version": "2026-09-28-v2",
        "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "categories": data["cats"],
        "assets": data["assets"],
    }
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    ids = [a["id"] for a in payload["assets"]]
    assert len(ids) == len(set(ids)), "duplicate asset ids!"
    for a in payload["assets"]:
        assert a["license"] in ("cc0", "cc-by", "cc-by-4.0", "free-commercial", "free-with-credit", "learning-only", "mixkit-free", "self-made"), a["id"] + " bad license"
    print("MANIFEST OK:", OUT)
    print("categories:", len(payload["categories"]), "| assets:", len(payload["assets"]), "| id unique + license enum OK")

if __name__ == "__main__":
    main()
