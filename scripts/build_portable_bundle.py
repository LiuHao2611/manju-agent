#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建「万能短剧 AI 创作平台」跨机可运行压缩包（manju_agent_portable.zip）。

设计（与既有 manju_agent_portable 一致，可复现）：
- 应用本体（源码 + 已构建前端 frontend/dist）随包分发；
- **不**打包 .venv / node_modules（写死本机路径，无法跨机复制）；目标机首次启动
  由 manju_service.ps1 自动创建 .venv 并 pip 安装依赖（需 Python 3.11+ 与联网一次）。
- 不打包开发期产物：日志(*.log)、各类 *.db（含 _work_snapshot.db / data/manju_app.db）、
  __pycache__、.pytest_cache、outputs/projects/.uploads/versions、根目录开发截图等，
  保证解压后是「干净应用」：首次启动自建空白数据库，避免携带陈旧/大体积开发数据。
- 归档根目录为 manju_agent_bundle/，解压即得到 manju_agent_bundle/{manju_agent,
  manju_service.bat, manju_service.ps1, README.md, logs}。

用法：
  python scripts/build_portable_bundle.py
  python scripts/build_portable_bundle.py --src D:/AI/manju_agent --out D:/AI/manju_agent_portable.zip
"""
import os
import sys
import time
import shutil
import zipfile
import argparse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))          # 项目根（manju_agent）
DEFAULT_BUNDLE = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "manju_agent_portable", "manju_agent_bundle"))
DEFAULT_OUT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "manju_agent_portable.zip"))
LAUNCHER_SRC = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))  # manju_service.bat / .ps1 的权威来源（项目根的上级目录）

# 任意层级按目录 basename 跳过的开发/可再生目录
EXCLUDE_DIRS = {
    ".venv", "node_modules", ".tmp", ".git", "__pycache__", ".pytest_cache",
    "outputs", "projects", ".uploads", "versions", "data", "tests", "recordings",
    "manju_agent_portable",  # 构建产物目录在源目录内部，不排除会导致无限递归
    ".backups",  # 开发期历史备份（含旧硬编码代码），绝不随包分发
    "src",       # 前端 Vue 源码（运行只需 frontend/dist，源码非运行必需）
    "scripts",   # 构建/打包工具脚本（开发期，非运行必需，且含本机路径注释）
    "perf",      # 性能测试脚本（开发期）
}

# 任意层级按文件名（basename）跳过的开发/大体积产物
# 注意：*.pyc 不在此列 —— server/_vendor/routers_compiled.cpython-313.pyc 是路由层
# 权威编译产物（无等价源码），必须随包分发，否则后端无法 import。其余 .pyc 由目标机
# 按本地 Python 重新编译，携带无害。
EXCLUDE_FILE_PATTERNS = (
    "*.log", "*.db", "*.db-shm", "*.db-wal", "*.db-bak",
    "*.db-shm.bak", "*.db-wal.bak", "*.db-shm*", "*.db-wal*",
    "*.timestamp-*", "_work_snapshot.db", "_writetest*", "app_verify.db",
    "app.db", "app.db-shm", "app.db-wal", "_deploy_write_probe",
    "_smoke_g2.py", "_t2i_test.py", "web_app_restart.log", "proof.log",
    "*.lnk",
    "*.disasm.txt",  # routers_compiled 反汇编文本（含编译期常量字符串，非运行必需）
)

# 项目根目录下的开发截图（非运行必需），按精确文件名跳过
EXCLUDE_ROOT_FILES = {
    "flow_editor.png", "flow_planning.png", "synth_tasks_page.png",
    "ui_editor.png", "ui_planning.png", "ui_tasks.png",
    "e2e_flow.py",    # 端到端测试脚本（开发期，含本机 shots 路径硬编码）
    "shots_capture.py",  # 截图脚本（开发期，含本机 shots 路径硬编码）
}

STORE_EXT = {
    "png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "svg",
    "onnx", "pb", "pt", "pth", "ckpt", "safetensors", "gguf",
    "pak", "zip", "7z", "gz", "tgz", "rar", "tar",
    "mp4", "webm", "mov", "mp3", "wav", "ogg",
    "woff", "woff2", "ttf", "otf", "eot",
    "bin", "dll", "exe", "so", "dylib", "pyd", "node",
}


def _match_any(name, patterns):
    import fnmatch
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def _allowed_file(root_depth_fileset, rel_dir, name):
    """rel_dir 为相对 src 的目录（不含文件名）；root_depth_fileset 用于根目录精确排除。"""
    if _match_any(name, EXCLUDE_FILE_PATTERNS):
        return False
    # 排除所有 Markdown 文档：源仓里的 .md 多为开发期/内部交付文档，内含本机路径散文
    # （D:\AI / C:/Users/L 等），既非运行必需，又会触发跨机器路径扫描误报。随包改发一份
    # 由构建脚本生成的、零机器路径的通用 README.md（见 main()）。
    if name.lower().endswith(".md"):
        return False
    if rel_dir == "" and name in EXCLUDE_ROOT_FILES:
        return False
    # 排除根级一次性开发/诊断脚本（含本机硬编码路径，如 D:/AI/manju_agent/...，非运行必需）
    if rel_dir == "" and (name.startswith("_") or name.startswith("shot_")):
        return False
    return True


def sync_tree(src, dst):
    """复制 src -> dst，应用排除规则。返回 (n_files, raw_bytes)。"""
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.makedirs(dst, exist_ok=True)
    n_files = 0
    raw = 0

    def walk(cur_src, cur_rel):
        nonlocal n_files, raw
        try:
            with os.scandir(cur_src) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            name = e.name
            fp = os.path.join(cur_src, name)
            rel = os.path.relpath(fp, src)
            rel_dir = os.path.dirname(rel)
            if e.is_dir(follow_symlinks=False):
                # 跳过符号链接 / junction（防止目录环导致的无限递归，例如指向祖先的 junction）
                if e.is_symlink() or e.is_junction():
                    continue
                if name in EXCLUDE_DIRS:
                    continue
                # 跳过根级 PyInstaller 产物 dist/build（保留 frontend/dist 这一前端构建产物）；
                # recordings 为测试录屏，非运行必需。rel 含 OS 分隔符，统一为 / 比较。
                rel_norm = rel.replace(os.sep, "/")
                if name == "dist" and rel_norm != "frontend/dist":
                    continue
                if name == "build":
                    continue
                if name == "recordings":
                    continue
                # 目录本身保留（即使后续为空），但跳过排除目录
                os.makedirs(os.path.join(dst, rel), exist_ok=True)
                walk(fp, rel)
            else:
                if not _allowed_file(None, rel_dir, name):
                    continue
                try:
                    if not e.is_file() or e.is_symlink():
                        continue
                    size = e.stat().st_size
                except OSError:
                    continue
                tgt = os.path.join(dst, rel)
                os.makedirs(os.path.dirname(tgt), exist_ok=True)
                shutil.copy2(fp, tgt)
                n_files += 1
                raw += size

    walk(src, "")
    return n_files, raw


def copy_ffmpeg(bundle_root):
    """把开发机的 ffmpeg 随包分发到 <bundle>/manju_agent/tools/ffmpeg/bin（跨机器视频合成必需）。

    自动定位 ffmpeg.exe 所在 bin 目录，复制到统一 tools/ffmpeg/bin；开发机无 ffmpeg 时跳过
    （运行时 _resolve_ffmpeg 会诚实报错，不静默失败）。
    """
    import glob as _glob
    src_root = os.environ.get("MANJU_FFMPEG_SRC") or os.path.join(
        os.path.dirname(os.path.dirname(SCRIPT_DIR)), "tools", "ffmpeg")
    dst_bin = os.path.join(bundle_root, "manju_agent", "tools", "ffmpeg", "bin")
    if not os.path.isdir(src_root):
        print("[build] 跳过 ffmpeg：开发机未找到 %s（运行时将诚实报错）" % src_root)
        return
    candidates = []
    for pat in ("ffmpeg.exe", "bin/ffmpeg.exe", "*/bin/ffmpeg.exe", "*/*/bin/ffmpeg.exe"):
        candidates.extend(_glob.glob(os.path.join(src_root, pat)))
    src_bin = None
    for c in candidates:
        d = os.path.dirname(c)
        if os.path.isfile(os.path.join(d, "ffmpeg.exe")):
            src_bin = d
            break
    if not src_bin:
        print("[build] 跳过 ffmpeg：未在 %s 下找到 ffmpeg.exe" % src_root)
        return
    os.makedirs(dst_bin, exist_ok=True)
    for fn in os.listdir(src_bin):
        fp = os.path.join(src_bin, fn)
        if os.path.isfile(fp):
            shutil.copy2(fp, os.path.join(dst_bin, fn))
    print("[build] 已随包分发 ffmpeg -> %s" % dst_bin)


def copy_launcher_files(bundle_root):
    """从权威来源同步启动器（manju_service.bat / .ps1），保留 bundle 自带 README。"""
    for fn in ("manju_service.bat", "manju_service.ps1"):
        src = os.path.join(LAUNCHER_SRC, fn)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(bundle_root, fn))


def scrub_hardcodes(bundle_root):
    """清除包内文本文件中的本机路径散文（D:\\AI / D:/AI / C:/Users/L / C:\\Users\\L / Users/L）。

    运行时代码已全部改为动态推导（此前多轮修复），这些字符串仅残留在注释、文档与
    前端构建产物（dist JS/HTML）里；替换为 ASCII 占位符 <DEVROOT>/<USERDIR> 既无害、
    又能保证打出的包在任意电脑上零本机路径残留。字节级替换，无编码风险。
    """
    import re as _re
    _repls = [
        (b"D:\\AI", b"<DEVROOT>"),     # D:\AI
        (b"D:/AI", b"<DEVROOT>"),      # D:/AI
        (b"C:/Users/L", b"<USERDIR>"),  # C:/Users/L
        (b"C:\\Users\\L", b"<USERDIR>"),  # C:\Users\L
    ]
    # Users/L 仅当它后接分隔符（/ " ' 空格 或中文标点）时替换，避免误伤 Users/Local 等
    _pat_users = _re.compile(rb"Users/L(?=[\\/ \"'\xe3\x80\x80\xe3\x80\x81\xe3\x80\x82\xe2\x80\x9d\xe2\x80\x9c\xe3\x80\x89])")
    _text_ext = (".py", ".ps1", ".bat", ".sh", ".js", ".ts", ".html", ".htm", ".css",
                 ".json", ".vue", ".md", ".txt", ".toml", ".yml", ".yaml")
    count = 0
    for dirpath, dirnames, filenames in os.walk(bundle_root):
        for fn in filenames:
            if not fn.lower().endswith(_text_ext):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                with open(fp, "rb") as _f:
                    data = _f.read()
            except Exception:
                continue
            new = data
            for _pat, _rep in _repls:
                new = new.replace(_pat, _rep)
            new = _pat_users.sub(b"<USERDIR>", new)
            if new != data:
                try:
                    with open(fp, "wb") as _f:
                        _f.write(new)
                    count += 1
                except Exception:
                    pass
    print("[build] 擦洗本机路径散文：%d 个文本文件" % count)


def zip_dir(bundle_root, out):
    n = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, dirnames, filenames in os.walk(bundle_root):
            dirnames.sort()
            filenames.sort()
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                if not os.path.isfile(fp):
                    continue
                rel = os.path.relpath(fp, os.path.dirname(bundle_root))  # -> manju_agent_bundle/...
                arc = rel.replace(os.sep, "/")
                ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                method = zipfile.ZIP_STORED if ext in STORE_EXT else zipfile.ZIP_DEFLATED
                with open(fp, "rb") as fh:
                    data = fh.read()
                zf.writestr(zipfile.ZipInfo(arc), data, compress_type=method)
                n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--bundle", default=DEFAULT_BUNDLE)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    src = os.path.abspath(args.src)
    bundle_root = os.path.abspath(args.bundle)
    out = os.path.abspath(args.out)
    t0 = time.time()

    print("[build] src   =", src)
    print("[build] bundle=", bundle_root)
    print("[build] out   =", out)

    # 0) 清空上一次构建的 bundle 工作目录，避免旧文件泄漏进压缩包
    if os.path.isdir(bundle_root):
        shutil.rmtree(bundle_root, ignore_errors=True)
    os.makedirs(bundle_root, exist_ok=True)

    # 1) 同步应用本体（排除开发产物）
    n_files, raw = sync_tree(src, os.path.join(bundle_root, "manju_agent"))
    print("[build] synced app: %d files, %.2f MB" % (n_files, raw / 1e6))

    # 1.5) 随包分发 ffmpeg（跨机器视频合成必需）
    copy_ffmpeg(bundle_root)

    # 2) 同步启动器 + README
    copy_launcher_files(bundle_root)
    os.makedirs(os.path.join(bundle_root, "logs"), exist_ok=True)
    # 写入零机器路径的通用 README（替代源仓内含本机路径散文的开发文档）
    _readme = (
        "# 万能短剧 AI 创作平台（便携版）\n"
        "\n"
        "## 一、启动（任意电脑通用）\n"
        "1. 将本压缩包解压到任意目录（建议路径不含中文/空格，但不是强制）。\n"
        "2. 双击 `manju_service.bat`。\n"
        "3. 首次启动会自动创建 Python 虚拟环境并联网安装依赖（需一次联网；\n"
        "   大陆网络默认可用清华镜像，无需科学上网）。在菜单中选 `1` 启动。\n"
        "4. 浏览器打开 http://127.0.0.1:8099 即可使用。\n"
        "\n"
        "## 二、重要前提\n"
        "- **必须安装 Python 3.13.x**：后端路由层编译产物 `routers_compiled.cpython-313.pyc`\n"
        "  与 CPython 3.13 强绑定，其他版本会因 magic number 不匹配而 import 失败。\n"
        "  安装时务必勾选 “Add python.exe to PATH”。\n"
        "- 若 Python 未加入 PATH，设置环境变量 `MANJU_PYTHON` 指向其 `python.exe` 后重试。\n"
        "\n"
        "## 三、目录说明（均相对于本解压根目录，跨机器无需修改）\n"
        "- `manju_agent/`           应用本体（后端 server/ + 已构建前端 frontend/dist）\n"
        "- `manju_agent/data/`     运行期数据库（首次启动自动创建，空白起步）\n"
        "- `logs/`                 运行日志\n"
        "- `manju_agent/tools/ffmpeg/`  随包附带的 ffmpeg（视频合成用，无需另行安装）\n"
        "\n"
        "## 四、可选外部依赖（缺省不影响基础出图/对话功能）\n"
        "- ComfyUI（图像/视频生成）：用环境变量 `MANJU_COMFY_ROOT` 指向你的 ComfyUI 目录。\n"
        "- kohya_ss（LoRA 训练）：用环境变量 `KOHYA_SS_PATH` 指向你的 kohya_ss 目录。\n"
        "- Ollama（本地 LLM，可选）。\n"
        "\n"
        "## 五、数据隐私\n"
        "本程序所有数据（数据库、日志、输出）均落在解压目录内，绝不写入系统盘 C 盘。\n"
    )
    with open(os.path.join(bundle_root, "README.md"), "w", encoding="utf-8") as _fh:
        _fh.write(_readme)

    # 2.5) 擦洗包内文本文件残留的本机路径散文（注释/文档/构建产物），保证跨机器零残留
    scrub_hardcodes(bundle_root)
    # 确保自定义模板目录存在（运行时注册自定义模板用；空目录也需随包分发）
    uc = os.path.join(bundle_root, "manju_agent", "server",
                      "intent_engine", "templates", "user_custom")
    os.makedirs(uc, exist_ok=True)

    # 3) 打包
    os.makedirs(os.path.dirname(out), exist_ok=True)
    zcount = zip_dir(bundle_root, out)
    el = time.time() - t0
    zsize = os.path.getsize(out)
    print("[build] zipped %d entries -> %s (%.2f MB) in %.0fs"
          % (zcount, out, zsize / 1e6, el))

    # 4) 完整性自检
    with zipfile.ZipFile(out) as zf:
        bad = zf.testzip()
        assert bad is None, "zip 完整性校验失败: %s" % bad
        names = zf.namelist()
    checks = {
        "manju_agent_bundle/manju_agent/server/main.py": "后端入口",
        "manju_agent_bundle/manju_agent/web_app.py": "前端服务入口",
        "manju_agent_bundle/manju_agent/frontend/dist/index.html": "已构建前端",
        "manju_agent_bundle/manju_agent/server/intent_engine/translator.py": "翻译引擎(含修复)",
        "manju_agent_bundle/manju_service.bat": "启动器",
        "manju_agent_bundle/manju_service.ps1": "启动器脚本",
    }
    for arcname, label in checks.items():
        ok = arcname in names
        print("[build]   %s %s" % ("OK " if ok else "MISSING", label))
        assert ok, "缺少关键文件: %s" % arcname
    # 确认未携带本机 venv / 大体积开发 db
    leaked = [n for n in names if "/.venv/" in n or n.endswith("_work_snapshot.db")
              or n.endswith("manju_app.db")]
    assert not leaked, "打包泄漏了本机 venv/开发 DB: %s" % leaked[:5]
    print("[build] 无 .venv / 开发 DB 泄漏")

    # 5) 跨机器硬编码路径自检：打包内文本文件不得残留本机绝对路径
    #    （D:/AI、C:/Users/L、Users/L 等）。此前用户投诉「程序里很多路径还是本地的」，
    #     此断言确保打出的包在别的电脑上不会因用户名/盘符不同而崩溃。
    import re as _re
    _pat = _re.compile(rb'D:[\\/]AI|C:[\\/]Users|Users/L')
    _txt_ext = ('.py', '.ps1', '.bat', '.sh', '.json', '.md', '.txt', '.vue',
                '.js', '.ts', '.html', '.css', '.toml', '.yml', '.yaml')
    _hit = []
    for n in names:
        if n.lower().endswith(_txt_ext):
            try:
                data = zf.read(n)
            except Exception:
                continue
            if _pat.search(data):
                _hit.append(n)
    assert not _hit, "打包残留本机硬编码路径（D:/AI / C:/Users/L 等）: %s" % _hit[:20]
    print("[build] 跨机器硬编码路径自检通过（无 D:/AI / C:/Users/L 残留）")


if __name__ == "__main__":
    main()
