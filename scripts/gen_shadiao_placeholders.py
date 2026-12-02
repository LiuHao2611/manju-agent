#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""沙雕动画模块 · 占位素材 SVG 生成器（python 版，node 在本机异常挂起时的通道）
单一来源：src/data/shadiaoAssets.js（按块正则提取字段，纯只读不执行 JS）。
生成到 frontend/public/shadiao-assets/<分类>/sd_<id>.svg。幂等覆盖，可复跑。"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "data", "shadiaoAssets.js")
OUT = os.path.join(ROOT, "frontend", "public", "shadiao-assets")


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def main():
    with open(SRC, encoding="utf-8") as f:
        js = f.read()

    cat_icon = {}
    for m in re.finditer(r"key: '(\w+)', label: '[^']*', icon: '([^']*)'", js):
        cat_icon[m.group(1)] = m.group(2)
    cat_colors = {}
    for m in re.finditer(r"(\w+): '#([0-9a-fA-F]{6})'", js):
        cat_colors[m.group(1)] = "#" + m.group(2).lower()

    # 按对象块拆分（块以 id: 开头，到下一块或结尾）
    blocks = re.split(r"\n\s*\{ id: '", js)[1:]
    n = 0
    for blk in blocks:
        mid = re.match(r"(sd_[a-z]+_\d+)'(.*)$", blk, re.S)
        if not mid:
            continue
        aid, body = mid.group(1), mid.group(2)
        cat = re.search(r"category: '([^']+)'", body)
        name = re.search(r"name: '([^']+)'", body)
        lic = re.search(r"license: '([^']+)'", body)
        w = re.search(r"width: (\d+)", body)
        h = re.search(r"height: (\d+)", body)
        file_m = re.search(r"file: '([^']+)'", body)
        if not (cat and name and lic and file_m and file_m.group(1).endswith(".svg")):
            continue
        cat_k = cat.group(1)
        name_s = name.group(1)
        lic_s = lic.group(1)
        width = int(w.group(1)) if w else 512
        height = int(h.group(1)) if h else 512
        color = cat_colors.get(cat_k, "#9aa5b5")
        icon = cat_icon.get(cat_k, "🧃")
        short = name_s if len(name_s) <= 14 else name_s[:14] + "…"
        fs_icon = max(34, min(96, width // 8))
        fs_name = max(14, round(width / 30))
        fs_id = max(11, round(width / 42))
        fs_meta = max(10, round(width / 48))
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
            '  <rect width="100%" height="100%" fill="{color}" opacity="0.22"/>\n'
            '  <rect width="96%" height="96%" x="2%" y="2%" rx="18" fill="none" stroke="{color}" stroke-width="5" opacity="0.8"/>\n'
            '  <text x="50%" y="42%" font-size="{fs_icon}" text-anchor="middle" dominant-baseline="middle">{icon}</text>\n'
            '  <text x="50%" y="64%" font-size="{fs_name}" text-anchor="middle" fill="#ffffff" font-family="\'PingFang SC\',\'Microsoft YaHei\',sans-serif" font-weight="600">{name}</text>\n'
            '  <text x="50%" y="{y_id}" font-size="{fs_id}" text-anchor="middle" fill="rgba(255,255,255,0.75)" font-family="Consolas,monospace">{aid} · {lic}</text>\n'
            '  <text x="50%" y="{y_meta}" font-size="{fs_meta}" text-anchor="middle" fill="rgba(255,255,255,0.55)">V0.1 占位素材 · 待替换</text>\n'
            "</svg>\n"
        ).format(
            w=width, h=height, color=color, fs_icon=fs_icon, icon=icon,
            name=esc(short), y_id=round(height * 0.8), fs_id=fs_id, fs_name=fs_name,
            aid=esc(aid), lic=esc(lic_s), y_meta=round(height * 0.9), fs_meta=fs_meta,
        )
        out = os.path.join(OUT, file_m.group(1).replace("/", os.sep))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fo:
            fo.write(svg)
        n += 1
    print("generated %d placeholder svg -> %s" % (n, OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
