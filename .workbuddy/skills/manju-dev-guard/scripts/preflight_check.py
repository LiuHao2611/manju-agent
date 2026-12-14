#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
manju-dev-guard · 静态预检脚本（只读，不改动任何文件）

在动手改万能短剧 AI 创作平台(manju_agent)代码之前运行，核对若干高频踩坑红线：
  1) cwd 是否在 D:\\AI 之下（FS-03 临时/文件操作仅限 D:\\AI）
  2) MANJU_DB_PATH 解析与存在性（真实库是 server/_work_snapshot.db，非 data/manju_app.db）
  3) 所有 ApiError("NAME") 是否都在 common.py:ERROR_CODES 登记（漏登记→静默回落 500）
  4) routers.py 是否误用 @app.get/@app.post 装饰器（应 @api.*，否则 7788 起不来）
  5) launcher.py 是否有 os.kill(pid, 0)（Windows 下等于发 Ctrl+C 杀死后端）

输出 PASS / WARN / FAIL。默认遇 FAIL 不退出非 0；加 --strict 时遇 FAIL 退出码 1（可作 CI/提交前 gate）。
也可加 --json 输出机器可读结果。
"""
import os
import re
import sys
from pathlib import Path

# 仓库根解析：本脚本可能随 skill 装在项目内（<proj>/.workbuddy/skills/...），
# 也可能装在用户级（~/.workbuddy/skills/...）。不能靠 __file__ 反推项目根 —— 用户级安装
# 会把 ROOT 反推到 ~（如 C:\Users\L），导致找不到 server/，所有代码检查被静默「跳过」。
# 解析优先级：--root 参数 > MANJU_PROJECT_ROOT 环境变量
#            > 从 cwd 向上找「含 AGENTS.md 且含 server/」的目录
#            > 从本文件同规则向上找 > 兜底到 cwd（至少 FS-03 可用）。
def _resolve_root():
    args = sys.argv[1:]
    if "--root" in args:
        i = args.index("--root")
        if i + 1 < len(args):
            return Path(args[i + 1]).resolve()
    env = os.environ.get("MANJU_PROJECT_ROOT")
    if env:
        return Path(env).resolve()
    probe = [Path(os.getcwd()).resolve()]
    probe += probe[0].parents
    here = Path(__file__).resolve()
    probe.append(here)
    probe += here.parents
    for d in probe:
        if (d / "AGENTS.md").is_file() and (d / "server").is_dir():
            return d
    return probe[0]  # 兜底 cwd；server 相关检查可能「跳过」


ROOT = _resolve_root()
ROOT_DETECTED = (ROOT / "AGENTS.md").is_file() and (ROOT / "server").is_dir()

REPO_ALLOW_PREFIX = Path("D:/AI")                         # FS-03：仅限 D:\AI
EXPECTED_DB = ROOT / "server" / "_work_snapshot.db"
FALLBACK_DB = ROOT / "data" / "manju_app.db"

results = []  # (level, check, detail)


def add(level, check, detail=""):
    results.append((level, check, detail))


def scan_py_files(base: Path):
    out = []
    if base.exists():
        for p in base.rglob("*.py"):
            # 跳过 .venv / 打包产物 / 编译缓存
            parts = set(p.parts)
            if ".venv" in parts or "__pycache__" in parts or ".git" in parts:
                continue
            out.append(p)
    return out


def check_cwd():
    try:
        cwd = Path(os.getcwd()).resolve()
    except Exception as e:
        add("FAIL", "FS-03 cwd 可读", f"无法读取当前目录: {e}")
        return
    try:
        cwd.relative_to(REPO_ALLOW_PREFIX)
        add("PASS", "FS-03 工作目录在 D:\\AI 下", str(cwd))
    except ValueError:
        add("WARN", "FS-03 工作目录不在 D:\\AI 下",
            f"当前 cwd={cwd}；FS-03 要求文件操作仅限 D:\\AI（临时文件放 .tmp）")


def check_db_path():
    env = os.environ.get("MANJU_DB_PATH")
    if env:
        p = Path(env)
        if p.exists():
            add("PASS", "DB 路径(MANJU_DB_PATH)存在", str(p))
        else:
            add("WARN", "DB 路径(MANJU_DB_PATH)指向不存在文件", str(p))
        if p.resolve() == FALLBACK_DB.resolve():
            add("WARN", "DB 指向 data/manju_app.db",
                "项目约定真实库是 server/_work_snapshot.db；连错库会丢项目/历史任务")
    else:
        # 未设环境变量时，launcher.py 默认用 _work_snapshot.db
        if EXPECTED_DB.exists():
            add("PASS", "DB 未设 MANJU_DB_PATH，将用默认 _work_snapshot.db（存在）", str(EXPECTED_DB))
        else:
            add("WARN", "DB 未设 MANJU_DB_PATH 且默认 _work_snapshot.db 不存在",
                f"路径: {EXPECTED_DB}；重启后端前请确认 MANJU_DB_PATH")


def check_apierror_registry():
    common_py = ROOT / "server" / "common.py"
    if not common_py.exists():
        add("WARN", "ApiError 登记检查跳过", f"未找到 {common_py}")
        return
    text = common_py.read_text(encoding="utf-8", errors="ignore")

    # 提取 ERROR_CODES 里的 name 键：形如 "NAME": (40001, ...) 或 'NAME': (...)
    reg = set(re.findall(r'["\']([A-Z][A-Z0-9_]{2,})["\']\s*:\s*\(\s*\d{4,5}', text))

    # 占位符/示例 token 不是真实错误码，排除误报（如测试 docstring 里的 ApiError("NAME")）
    PLACEHOLDER = {"NAME", "XXX", "YYY", "EXAMPLE", "TEST", "FOO", "BAR"}
    # 扫描 server 下所有 ApiError("NAME") / ApiError('NAME') 用法（排除变量型 ApiError(var)）
    used = set()
    files = scan_py_files(ROOT / "server")
    pat = re.compile(r'ApiError\(\s*["\']([A-Z][A-Z0-9_]{2,})["\']')
    for f in files:
        try:
            content = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for m in pat.finditer(content):
            name = m.group(1)
            if name in PLACEHOLDER:
                continue
            used.add(name)
    unregistered = sorted(used - reg)
    if unregistered:
        sample = ", ".join(unregistered[:20])
        more = "" if len(unregistered) <= 20 else f" …(共 {len(unregistered)} 个)"
        add("FAIL", "ApiError 存在未登记 name（将静默回落 HTTP 500）",
            f"{sample}{more}；须补登到 common.py:ERROR_CODES")
    else:
        add("PASS", "ApiError 全部已登记", f"扫描到 {len(used)} 个 ApiError name，均在 ERROR_CODES")


def check_routers_decorators():
    routers_py = ROOT / "server" / "routers.py"
    if not routers_py.exists():
        add("WARN", "routers.py 检查跳过", f"未找到 {routers_py}")
        return
    text = routers_py.read_text(encoding="utf-8", errors="ignore")
    bad = re.findall(r'^\s*@app\.(get|post|put|delete|patch|route)\(', text, re.MULTILINE)
    if bad:
        add("FAIL", "routers.py 误用 @app.* 装饰器（app 未定义，7788 起不来）",
            f"发现 {len(bad)} 处；应改为 @api.get/@api.post")
    else:
        add("PASS", "routers.py 未误用 @app.* 装饰器", "新增端点应使用 @api.post/@api.get")


def check_launcher_oskill():
    launcher_py = ROOT / "server" / "launcher.py"
    if not launcher_py.exists():
        add("WARN", "launcher.py 检查跳过", f"未找到 {launcher_py}")
        return
    text = launcher_py.read_text(encoding="utf-8", errors="ignore")
    # 红线本质：Windows 下用 os.kill(pid, 0) 做存在性探测 = 发 Ctrl+C 杀死后端。
    # 合规写法：nt 分支改用 ctypes.OpenProcess，os.kill(pid, 0) 仅作非 Windows(POSIX) fallback。
    # 判定：若文件已用 ctypes.OpenProcess 守卫 → 视为合规（os.kill 只走非 nt 路径）；
    #       若既无 ctypes 守卫又出现 os.kill(pid, 0) → 真红线，FAIL。
    has_openprocess = "OpenProcess" in text
    oskill0 = re.search(r'os\.kill\(\s*\S+?\s*,\s*0\s*\)', text) is not None
    if oskill0 and not has_openprocess:
        add("FAIL", "launcher.py 含 os.kill(pid, 0) 且无 ctypes.OpenProcess 守卫（Windows 下会杀死后端）",
            "进程探测改用 ctypes.OpenProcess")
    elif oskill0 and has_openprocess:
        add("PASS", "launcher.py 进程探测已用 ctypes.OpenProcess 守卫",
            "os.kill(pid, 0) 仅位于非 Windows fallback（POSIX 合法），nt 分支安全")
    else:
        add("PASS", "launcher.py 无 os.kill(pid, 0) 风险", "进程探测应使用 ctypes.OpenProcess")


def main():
    args = sys.argv[1:]
    strict = "--strict" in args
    as_json = "--json" in args

    if not ROOT_DETECTED:
        add("WARN", "项目根未自动识别，已回退到 cwd",
            f"ROOT={ROOT}；部分检查可能「跳过」。请切到项目根目录，或设 "
            f"MANJU_PROJECT_ROOT，或用 --root <path>")
    check_cwd()
    check_db_path()
    check_apierror_registry()
    check_routers_decorators()
    check_launcher_oskill()

    if as_json:
        import json
        print(json.dumps(
            [{"level": l, "check": c, "detail": d} for l, c, d in results],
            ensure_ascii=False, indent=2))
    else:
        print("=" * 64)
        print(" manju-dev-guard · 静态预检（只读，不改动任何文件）")
        print("=" * 64)
        for level, check, detail in results:
            mark = {"PASS": "✔ PASS", "WARN": "⚠ WARN", "FAIL": "✘ FAIL"}[level]
            line = f"[{mark}] {check}"
            print(line)
            if detail:
                for sub in detail.split("\n"):
                    print(f"        {sub}")
        n_fail = sum(1 for r in results if r[0] == "FAIL")
        n_warn = sum(1 for r in results if r[0] == "WARN")
        print("-" * 64)
        print(f" 结果: {n_fail} FAIL / {n_warn} WARN / "
              f"{sum(1 for r in results if r[0]=='PASS')} PASS")
        if n_fail:
            print(" 存在 FAIL：未修复前不要交付。")
        print("=" * 64)

    if strict and any(r[0] == "FAIL" for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
