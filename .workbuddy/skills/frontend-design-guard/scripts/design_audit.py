#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端设计静态门禁（只读）。

用法：python design_audit.py <文件或目录> [更多路径...]
退出码：0=PASS，1=FAIL（有硬违规），2=参数错误。

只检查可机器判定的规则；焦点是否唯一、留白是否合理等留给 SKILL.md 第 5 步
「实际查看截图」人工判定——不假装机器能代替审美。
"""
import os
import re
import sys

# 工作台允许的 font-size 阶梯（工作台密度，见 research-2026.md）
ALLOWED_FONT_SIZES = {9, 10, 11, 12, 13, 14, 16, 18, 24, 32}
# u2 token 前缀（唯一真源 src/styles/ui-v2.css）
TOKEN_PREFIX = "--u2-"
# 固定高度上限：超过即疑似制造空白（RE-01）
MAX_FIXED_HEIGHT = 160

HARD = []   # 必须修
WARN = []   # 建议修


def _rel(p):
    try:
        return os.path.relpath(p, os.getcwd()).replace("\\", "/")
    except ValueError:
        return p.replace("\\", "/")


def audit_file(path):
    try:
        text = open(path, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError) as e:
        WARN.append(f"{_rel(path)}: 读不了，跳过：{e}")
        return
    lines = text.splitlines()
    rel = _rel(path)

    # 1. 硬编码 hex 颜色（RE-04）：允许 token 定义文件本身
    if "ui-v2.css" not in rel:
        for i, line in enumerate(lines, 1):
            for m in re.finditer(r"#[0-9a-fA-F]{3,8}\b", line):
                # 忽略注释
                if line.lstrip().startswith(("/*", "*", "//")):
                    continue
                # 有语义的图例调色板（关系类型/状态）允许硬编码，但必须带 "调色板/图例/legend" 注释
                if re.search(r"(TYPES|LEGEND|PALETTE|图例|调色板)", "".join(lines[max(0, i - 6):i])):
                    WARN.append(f"{rel}:{i} 图例色 {m.group()} 硬编码 → 建议移进 ui-v2.css token 化")
                    continue
                HARD.append(f"{rel}:{i} 硬编码颜色 {m.group()} → 改用 var(--u2-*)")

    # 2. 字号越界（RE-02）
    for i, line in enumerate(lines, 1):
        for m in re.finditer(r"font-size:\s*(\d+(?:\.\d+)?)px", line):
            v = float(m.group(1))
            if v not in ALLOWED_FONT_SIZES:
                HARD.append(f"{rel}:{i} font-size {v}px 不在阶梯 {sorted(ALLOWED_FONT_SIZES)}")

    # 3. 固定大高度（RE-01）
    for i, line in enumerate(lines, 1):
        for m in re.finditer(r"(?<!min-)(?<!max-)height:\s*(\d+)px", line):
            v = int(m.group(1))
            if v > MAX_FIXED_HEIGHT:
                HARD.append(f"{rel}:{i} 固定 height {v}px > {MAX_FIXED_HEIGHT} → 疑似制造空白，改 min-height+auto")

    # 4. @click 但无 cursor:pointer（RE-06）
    if "@click" in text and "cursor: pointer" not in text and "cursor:pointer" not in text:
        WARN.append(f"{rel}: 有 @click 但没有 cursor:pointer → 可点击元素缺 affordance")

    # 5. 有列表/表格但无空态文案（RE-05 同类）
    if re.search(r"v-for=", text) and not re.search(r"(暂无|还没有|没有|empty|空)", text):
        WARN.append(f"{rel}: 有 v-for 但没看到空态文案 → 补 loading/empty/error 三态")

    # 6. 状态色但无文字伴随（RE-04）：粗略检查 --u2-amber/rose 用在 border/color 但同行无中文文案
    for i, line in enumerate(lines, 1):
        if re.search(r"var\(--u2-(amber|rose|primary)\)", line) and "border" in line and not re.search(r"[\u4e00-\u9fff]", line):
            WARN.append(f"{rel}:{i} 语义色用于边框且同行无文字说明 → 确认不靠颜色单独传意")


def main():
    args = sys.argv[1:]
    if not args:
        print("用法: python design_audit.py <文件或目录> [更多路径...]")
        return 2
    files = []
    for arg in args:
        if os.path.isdir(arg):
            for root, dirs, names in os.walk(arg):
                dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", ".git")]
                for n in names:
                    if n.endswith((".vue", ".css")):
                        files.append(os.path.join(root, n))
        elif os.path.isfile(arg):
            if arg.endswith((".vue", ".css")):
                files.append(arg)
            else:
                WARN.append(f"{_rel(arg)}: 非 .vue/.css，跳过")
        else:
            HARD.append(f"路径不存在: {arg}")

    for f in sorted(set(files)):
        audit_file(f)

    print("=== 前端设计门禁 ===")
    if HARD:
        print(f"FAIL — {len(HARD)} 项硬违规：")
        for x in HARD[:40]:
            print("  ✗ " + x)
        if len(HARD) > 40:
            print(f"  ... 还有 {len(HARD) - 40} 项")
    else:
        print("PASS — 无硬违规")
    if WARN:
        print(f"\nWARN — {len(WARN)} 项建议：")
        for x in WARN[:20]:
            print("  ! " + x)
    print(f"\n扫描 {len(set(files))} 个文件；硬违规 {len(HARD)}，建议 {len(WARN)}")
    return 1 if HARD else 0


if __name__ == "__main__":
    sys.exit(main())
