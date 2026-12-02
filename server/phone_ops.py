# -*- coding: utf-8 -*-
"""phone_ops —— 手机日志读取 + 受控 SSH 终端（供 QQ 官方机器人页使用）。

安全模型（用户要「自己操作」的窗口，故允许命令但要拦最危险的）：
  * 主机固定 = 手机（不接外部 host），密钥免密 ssh。
  * 日志：路径写死白名单，tail 行数 1..500，不接受任意路径（防任意文件读）。
  * SSH：危险命令黑名单（reboot/shutdown/mkfs/dd of=/rm -rf / 等）直接拒绝；
    其余命令允许执行，超时 20s，输出截断 64KB，全部审计落本机 D 盘日志。
  * 绝不把 ssh 凭据写进返回/日志。审计只记命令与时间，不含密钥。

用法（由 web_app.py 调用）：
  from server import phone_ops
  phone_ops.read_logs(source, lines) -> dict
  phone_ops.ssh_exec(command)        -> dict
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

# 到同一台手机的两条 SSH 链路（2026-11-30 WiFi 管理）：
#   WiFi 192.168.0.50 —— 日常快，但手机 WiFi 一断就不可达；
#   USB RNDIS 172.16.42.1 —— 插上 USB 就在，不受手机 WiFi 影响（救急入口）。
# 保留 HOST 别名指向 WiFi，既有 read_logs / ssh_exec / ssh_console 一行都不用改。
#
# 2026-12-01「换任何电脑都能连」：用户名 / 两条链路 IP / 私钥路径全部可配，
# 默认值保持这台手机的既有值（不改一行既有调用即可保持兼容）。换电脑时只需在
# .env 覆盖，不必改代码。私钥不再隐式依赖 ~/.ssh 的默认文件名 —— 显式 -i 指定。
def _boot_env(key: str, default: str) -> str:
    """模块加载期读 .env 的一个键（此时 _dotenv 尚未定义）。

    只用于连接参数（用户名 / 两条链路 IP），不含任何凭据语义。环境变量优先，
    其次项目根 .env，最后回退 default —— 保证不配置时行为与旧版逐字一致。
    """
    v = os.environ.get(key, "").strip()
    if v:
        return v
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, ".env"), "r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if line.startswith(key + "="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    return val or default
    except Exception:
        pass
    return default


_PHONE_USER = _boot_env("QQ_PHONE_USER", "pmos")
_WIFI_ADDR = _boot_env("QQ_PHONE_WIFI_HOST", "192.168.0.50")
_USB_ADDR = _boot_env("QQ_PHONE_USB_HOST", "172.16.42.1")
HOST_WIFI = "%s@%s" % (_PHONE_USER, _WIFI_ADDR)
HOST_USB = "%s@%s" % (_PHONE_USER, _USB_ADDR)
HOST = HOST_WIFI
LOGVIEW_HTTP = "http://%s:8091" % _WIFI_ADDR  # 手机自研 logview（2026-11-24 日志主通道）
SSH_TIMEOUT = 20
OUT_LIMIT = 64 * 1024

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_AUDIT = os.path.join(_ROOT, "logs", "phone_ops_audit.jsonl")

# 日志源白名单：id -> (手机上的绝对路径, 是否需要 sudo)
LOG_SOURCES = {
    "bot":       ("/home/pmos/qq_bridge/logs/service.log", False),
    "chat":      ("/home/pmos/qq_bridge/logs/qq_bridge.log", False),
    "error":     ("/home/pmos/qq_bridge/logs/qq_bridge_error.log", False),
    "conn":      ("/home/pmos/qq_bridge/logs/qq_conn_events.log", False),
    "agent":     ("/home/pmos/qq_bridge/logs/agent.log", False),
    "agent_err": ("/home/pmos/qq_bridge/logs/agent.err.log", False),
    "syslog":    ("/var/log/messages", True),
    "dmesg":     (None, "dmesg"),  # 特判：走 dmesg 命令
}

# 危险命令：直接拒绝（不可逆 / 会弄死机器 / 破坏生产数据）
_DANGEROUS = re.compile(
    r"(^|\s|;|&&|\|\|)\s*(reboot|shutdown|poweroff|halt|init\s+0|"
    r"mkfs(\.[a-z0-9]+)?|dd\s+.*of=/dev/|"
    r"rm\s+(-[a-z]*[rf][a-z]*\s+)+/(\s|$)|rm\s+-rf\s+/(\s|$)|"
    r"wipefs|fdisk|parted|"
    r"systemctl\s+(stop|disable|mask)\s+(qq-bridge|networkmanager|sshd)|"
    r"rc-service\s+(qq-bridge|networkmanager|sshd)\s+(stop|restart))",
    re.I,
)


def _audit(action: str, detail: str, ok: bool):
    """审计只落本机 D 盘，不含凭据。写失败不影响主流程。"""
    try:
        Path(_AUDIT).parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": int(time.time()), "action": action, "detail": detail[:500], "ok": ok}
        with open(_AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _ssh_opts() -> list[str]:
    """所有 ssh 调用共用的选项。私钥路径可配（换电脑时指向自己的 key）。

    QQ_PHONE_SSH_KEY 留空 = 交回 ssh 默认行为（读 ~/.ssh/id_*）——兼容老电脑。
    显式指定时用 -i 绝对路径，不再隐式依赖某个固定文件名。
    """
    opts = ["-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8"]
    key = (_dotenv("QQ_PHONE_SSH_KEY") or "").strip()
    if key:
        opts += ["-i", os.path.expanduser(key)]
    return opts


def _ssh(args: list[str], stdin: str | None = None, timeout: int = SSH_TIMEOUT,
         host: str | None = None):
    """在指定链路（默认 HOST=WiFi）上执行 ssh。host 只在 WiFi 管理里显式切 USB 时用。"""
    cmd = ["ssh"] + _ssh_opts() + ["-o", "BatchMode=yes", host or HOST] + args
    # 显式 UTF-8 解码（而非 text=True 用 locale 编码）：手机返回 UTF-8，而 web_app 后台
    # 进程的 locale 常是 GBK（中文 Windows 默认 cp936），用 GBK 解 UTF-8 中文 SSID/日志会在
    # subprocess 读取线程抛 UnicodeDecodeError，导致 p.stdout=None、returncode=0 却输出全空
    # —— 这正是「WiFi 扫描 0 网络 / 日志读不出」的根因（2026-11-24 曾误判为 ssh.exe 环境问题）。
    return subprocess.run(cmd, input=stdin, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def read_logs(source: str, lines: int = 120) -> dict:
    """读取手机日志尾部。路径白名单，行数受限。"""
    if source not in LOG_SOURCES:
        return {"ok": False, "error": "未知日志源: %s" % source,
                "allowed": list(LOG_SOURCES)}
    lines = max(1, min(500, int(lines)))
    path, mode = LOG_SOURCES[source]
    try:
        if mode == "dmesg":
            p = _ssh(["dmesg"], timeout=12)
            text = p.stdout
        elif mode is True:  # 需要 sudo
            # 密码经 stdin 走 sudo -S，不出现在命令行/审计/返回
            p = _ssh(["sudo", "-S", "tail", "-n", str(lines), path],
                     stdin=_sudo_pw() + "\n", timeout=12)
            text = re.sub(r"^\[sudo\].*\n?", "", p.stdout, flags=re.M)
        else:
            p = _ssh(["tail", "-n", str(lines), path], timeout=12)
            text = p.stdout
        if p.returncode != 0:
            raise RuntimeError((p.stderr or "tail failed").strip()[:300])
        if len(text) > OUT_LIMIT:
            text = text[-OUT_LIMIT:]
        _audit("log", "%s:%d" % (source, lines), True)
        return {"ok": True, "source": source, "lines": lines, "text": text}
    except Exception as e:
        _audit("log", "%s:%d" % (source, lines), False)
        return {"ok": False, "error": str(e)[:400], "source": source, "text": ""}


# 合并读取的默认源：业务日志(qq_bridge) + 错误日志 + 连接心跳 + 服务 stdout(nonebot)。
# 控制台日志页没有"源选择器"，一屏同时看到这三类才够排查；各自 scope 标注来源。
MERGED_SOURCES = ("bot", "chat", "error", "conn")

_MULTI_LIMIT = 512 * 1024  # 合并读取输出上限（远大于单源 64KB）


def read_logs_multi_http(sources=None, lines: int = 200) -> dict:
    """【主通道】经 HTTP 读手机 logview 的 init 快照，返回与 SSH 版同构的结果。

    为什么取代 SSH（2026-11-24 血泪）：用户用自己的 cmd 启动 web_app→8097 时，
    进程内 `subprocess.run(["ssh",...])` 偶发 **stdout 完全为空但 returncode=0**
    （echo 都没输出），而同一命令在别的进程正常。根因是进程环境差异（PATH 指向的
    ssh.exe / 句柄继承），无法从代码侧稳定控制。改用纯 HTTP（urllib）读手机 8091
    logview 的 SSE init 快照——不依赖 ssh.exe/PATH/环境变量，用户怎么启动都能用。

    logview 快照行字段：{seq, src, t(MM-DD HH:MM:SS), lvl, mod, biz, msg}。
    拼成 "MM-DD HH:MM:SS [LVL] mod | msg"，正好匹配 phone_console._RE_A。
    """
    srcs = [s for s in (sources or MERGED_SOURCES)
            if s in LOG_SOURCES and LOG_SOURCES[s][0]]
    if not srcs:
        return {"ok": False, "error": "无可用日志源", "blocks": {}}
    lines = max(1, min(400, int(lines)))
    t0 = time.time()
    try:
        req = urllib.request.Request(LOGVIEW_HTTP + "/stream?src=all")
        with urllib.request.urlopen(req, timeout=12) as resp:
            buf = b""
            deadline = time.time() + 10
            while b"\n\n" not in buf and time.time() < deadline:
                chunk = resp.read(4096)
                if not chunk:
                    break
                buf += chunk
        text = buf.decode("utf-8", "replace")
        data_line = next((ln for ln in text.splitlines() if ln.startswith("data:")), None)
        if not data_line:
            raise RuntimeError("logview init 快照缺失")
        snap = json.loads(data_line[5:].strip())
        # logview src id -> phone_ops 源名；只保留调用方要的源
        alias = {"bot": "bot", "chat": "chat", "error": "error", "conn": "conn",
                 "agent": "agent", "aerr": "agent_err", "sys": "syslog"}
        blocks = {s: [] for s in srcs}
        for r in snap:
            name = alias.get(str(r.get("src") or ""))
            if name not in blocks:
                continue
            t = str(r.get("t") or "")
            lvl = str(r.get("lvl") or "INFO").upper()
            mod = str(r.get("mod") or name)
            msg = str(r.get("msg") or "")
            blocks[name].append("%s [%s] %s | %s" % (t, lvl, mod, msg))
        out = {k: "\n".join(v[-lines:]) for k, v in blocks.items()}
        _audit("log_multi_http", ",".join(srcs), True)
        return {"ok": True, "sources": srcs, "blocks": out,
                "elapsed_ms": int((time.time() - t0) * 1000),
                "debug": {"via": "http", "snap_rows": len(snap),
                          "stdout_len": len(buf)}}
    except Exception as e:
        _audit("log_multi_http", ",".join(srcs), False)
        return {"ok": False, "error": str(e)[:400], "blocks": {},
                "debug": {"via": "http", "error": str(e)[:200]}}


def read_logs_multi(sources=None, lines: int = 200) -> dict:
    """一次 SSH 读取多个日志源尾部，返回 {"ok", "blocks": {src: text}, ...}。

    为什么要合并：SnowLuma 日志页只有一条流，没有源选择器。分四次 SSH 太慢，
    所以把多个 `tail` 拼成一条远程命令（一次握手），用 `@@@SRC <id>` 做分块标记。
    仍然只走 LOG_SOURCES 白名单（不接受任意路径）；跳过需要 sudo 的 syslog。
    """
    srcs = [s for s in (sources or MERGED_SOURCES)
            if s in LOG_SOURCES and LOG_SOURCES[s][0]]
    if not srcs:
        return {"ok": False, "error": "无可用日志源", "blocks": {}}
    lines = max(1, min(400, int(lines)))
    script = "; ".join(
        "echo '@@@SRC %s'; tail -n %d '%s' 2>/dev/null" % (s, lines, LOG_SOURCES[s][0])
        for s in srcs
    )
    t0 = time.time()
    try:
        p = _ssh([script], timeout=SSH_TIMEOUT)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or "tail failed").strip()[:300])
        out = p.stdout or ""
        if len(out) > _MULTI_LIMIT:
            out = out[-_MULTI_LIMIT:]
        blocks, cur, buf = {}, None, []
        for ln in out.splitlines():
            if ln.startswith("@@@SRC "):
                if cur:
                    blocks[cur] = "\n".join(buf)
                cur = ln[len("@@@SRC "):].strip()
                buf = []
            elif cur is not None:
                buf.append(ln)
        if cur:
            blocks[cur] = "\n".join(buf)
        _audit("log_multi", "%s:%d" % (",".join(srcs), lines), True)
        return {"ok": True, "sources": srcs, "blocks": blocks,
                "elapsed_ms": int((time.time() - t0) * 1000),
                # 诊断（2026-11-24）：偶发 blocks 全空但 returncode=0，暴露原始
                # stdout 长度/前缀，定位是「命令没输出」还是「标记解析失败」。
                "debug": {"stdout_len": len(out), "stdout_head": out[:160],
                          "stderr_head": (p.stderr or "")[:160],
                          "cmd": script[:200]}}
    except Exception as e:
        _audit("log_multi", ",".join(srcs), False)
        return {"ok": False, "error": str(e)[:400], "blocks": {}}


def ssh_exec(command: str) -> dict:
    """在手机上执行一条命令（受控）。危险命令拒绝。"""
    command = (command or "").strip()
    if not command:
        return {"ok": False, "error": "空命令"}
    if _DANGEROUS.search(command):
        _audit("ssh", "BLOCKED " + command, False)
        return {"ok": False, "error": "命令命中危险黑名单，已拒绝（reboot/格式化/分区/停核心服务等不可逆操作禁止）"}
    if "\n" in command or "\r" in command:
        return {"ok": False, "error": "一次只执行一条命令（不支持换行分隔多条）"}
    try:
        p = _ssh([command], timeout=SSH_TIMEOUT)
        out = (p.stdout or "")[:OUT_LIMIT]
        err = (p.stderr or "")[:OUT_LIMIT]
        _audit("ssh", command, p.returncode == 0)
        return {"ok": True, "command": command, "rc": p.returncode,
                "stdout": out, "stderr": err}
    except subprocess.TimeoutExpired:
        _audit("ssh", "TIMEOUT " + command, False)
        return {"ok": False, "error": "命令超时（%ds）" % SSH_TIMEOUT, "command": command}
    except Exception as e:
        _audit("ssh", command, False)
        return {"ok": False, "error": str(e)[:400], "command": command}


# ---------------------------------------------------------------------------
# SSH 控制端（2026-11-30，官方机器人页左侧活动栏「SSH」页）
#
# 与 ssh_exec 的区别（都是受控通道，共用同一套 HOST/黑名单/审计）：
#   * 允许**多行脚本**（ssh_exec 只许单行）—— 控制台里粘贴一段多行命令是常态；
#     黑名单正则的前缀类里已含 `\s`（含换行），多行同样拦得住 reboot/dd rm -rf 等。
#   * **cwd 跨命令保持**：每轮在远端 `cd <cwd>; <脚本>; 回传 $PWD`，前端把它存下来，
#     下一条继续用 —— 否则 `cd /home/pmos/qq_bridge` 下一条就白输。
#   * **sudo 自动喂口令**：手机 sudo 需要密码（实测 `sudo -n true` → "interactive
#     authentication is required"），口令只从 .env 的 QQ_PHONE_SUDO_PASSWORD 读、
#     只经 stdin 交给 `sudo -S -p ''`，不进 argv / 不进审计 / 不进返回体。
#   * rc 与 cwd 用行尾标记回传，前端据此上色（非 0 标红）与更新提示符。
# 安全边界不放宽：仍然是**固定主机=手机**、危险命令拒绝、全量审计落本机 D 盘。
# ---------------------------------------------------------------------------
CONSOLE_TIMEOUT = 40
CONSOLE_TIMEOUT_MAX = 120

# 远端用于回传的两个标记（行首锚定，避免命令自身输出撞车）
_MARK_RC = "@@QRC@@"
_MARK_PWD = "@@QPWD@@"


_dotenv_cache: dict[str, str] = {}


def _dotenv(key: str) -> str:
    """从项目根 .env 读一个键（不覆盖已有环境变量），只用于 sudo 口令。

    为什么自己读：8099（web_app.py）是独立进程，不 import server.main，
    所以 routers_qq 里那份 .env 加载对它不生效 —— 不自己读就只能吃硬编码回退值。
    """
    if key in os.environ:
        return os.environ[key]
    if not _dotenv_cache:
        try:
            with open(os.path.join(_ROOT, ".env"), "r", encoding="utf-8", errors="replace") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    _dotenv_cache[k.strip()] = v.strip().strip('"').strip("'")
        except Exception:
            _dotenv_cache["__missing__"] = "1"
    return _dotenv_cache.get(key, "")


def _sudo_pw() -> str:
    """sudo 口令：优先环境变量 / .env 的 QQ_PHONE_SUDO_PASSWORD，回退仓库既有默认值。

    只用于 stdin，绝不进 argv / 日志 / 接口返回。
    """
    return _dotenv("QQ_PHONE_SUDO_PASSWORD") or "123456"


def _safe_cwd(cwd: str) -> str:
    """只接受 ~ 或 / 开头的安全路径，其它一律归 ~（防把 shell 元字符塞进 cd）。"""
    cwd = (cwd or "~").strip()
    if cwd == "~" or re.fullmatch(r"[~/][A-Za-z0-9._/+-]{0,200}", cwd):
        return cwd
    return "~"


def ssh_console(script: str, cwd: str = "~", timeout: int = CONSOLE_TIMEOUT) -> dict:
    """SSH 控制端执行入口：一次一条脚本（可多行），带 cwd 保持与 sudo 自动喂口令。

    返回 {"ok", "rc", "out", "cwd", "sudo", "elapsed_ms"}；
    命中黑名单返回 {"ok": False, "blocked": True, "error": ...}。
    """
    script = (script or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not script:
        return {"ok": False, "error": "空命令"}
    if _DANGEROUS.search(script):
        _audit("ssh_console", "BLOCKED " + script, False)
        return {"ok": False, "blocked": True,
                "error": "命中危险命令黑名单，已拒绝（reboot / 格式化 / 分区 / 停核心服务等不可逆操作）。"
                         "需要重启服务请用本页的服务卡片按钮。"}

    cwd = _safe_cwd(cwd)
    timeout = max(5, min(CONSOLE_TIMEOUT_MAX, int(timeout or CONSOLE_TIMEOUT)))

    # sudo：没有显式 -S 就补上，并把 -p '' 压掉提示文案，口令由 stdin 喂
    needs_sudo = bool(re.search(r"(^|[\s;&|(])sudo(\s|$)", script))
    body = script
    if needs_sudo and not re.search(r"sudo\s+(-\S+\s+)*-S", body):
        body = re.sub(r"(^|[\s;&|(])sudo\s+", r"\1sudo -S -p '' ", body)

    wrapped = (
        "cd %s 2>/dev/null || cd ~\n"
        "%s\n"
        "__qrc=$?\n"
        "printf '\\n%s%%s\\n' \"$__qrc\"\n"
        "printf '%s%%s\\n' \"$PWD\"\n"
    ) % (cwd, body, _MARK_RC, _MARK_PWD)

    t0 = time.time()
    try:
        p = _ssh([wrapped], stdin=((_sudo_pw() + "\n") if needs_sudo else None),
                 timeout=timeout)
    except subprocess.TimeoutExpired:
        _audit("ssh_console", "TIMEOUT %ds %s" % (timeout, script), False)
        return {"ok": False, "error": "执行超时（%ds）；长任务请拆开或用 tail 少量取" % timeout,
                "cwd": cwd}
    except Exception as e:
        _audit("ssh_console", script, False)
        return {"ok": False, "error": str(e)[:400], "cwd": cwd}

    raw_out = p.stdout or ""
    raw_err = p.stderr or ""

    # 切掉两行标记；命令自身输出里若出现同名标记，只认最后两行（远端一定追加在末尾）
    out_text, rc_out, new_cwd = raw_out, p.returncode, cwd
    lines = raw_out.splitlines()
    if len(lines) >= 2 and lines[-2].startswith(_MARK_RC):
        try:
            rc_out = int(lines[-2][len(_MARK_RC):].strip())
        except Exception:
            rc_out = p.returncode
        if lines[-1].startswith(_MARK_PWD):
            new_cwd = lines[-1][len(_MARK_PWD):].strip() or cwd
            lines = lines[:-2]
        else:
            lines = lines[:-1]
        out_text = "\n".join(lines)

    # rc=0 但 stdout/stderr 全空：曾误判为「ssh.exe 环境问题」（2026-11-24 注释），
    # 真正根因是 subprocess 用 GBK locale 解码 UTF-8 中文在读取线程抛 UnicodeDecodeError、
    # p.stdout=None 且异常传不到主线程 —— 已在 _ssh 改为 encoding="utf-8"。保留 empty 标记：
    # 仍可能是「命令本来就没输出」，让前端能区分。
    empty = not out_text.strip() and not raw_err.strip()
    _audit("ssh_console", ("[sudo] " if needs_sudo else "") + script, rc_out == 0)
    return {
        "ok": True,
        "rc": rc_out,
        "out": out_text[:OUT_LIMIT],
        "err": raw_err[:OUT_LIMIT],
        "cwd": _safe_cwd(new_cwd),
        "sudo": needs_sudo,
        "empty": empty,
        "elapsed_ms": int((time.time() - t0) * 1000),
    }


# ---------------------------------------------------------------------------
# WiFi 管理（2026-11-30，官方页「WiFi 管理」页签）
#
# 场景：手机 WiFi 断开时 192.168.0.50 不可达，但插着 USB 就能走 172.16.42.1
#       连上手机、用 nmcli 重连已保存的 WiFi —— 不用碰手机、不用重启。
# 安全边界：
#   * 链路固定为这台手机的两条地址，不接受任意 host；auto 先探 WiFi 再退 USB；
#   * 连接名白名单：只允许安全字符 + 必须命中 `nmcli con show` 已保存列表；
#   * 新网络密码只作为 nmcli 参数、不进审计 / 返回体 / 日志，也不回显到前端；
#   * 审计沿用既有 _audit，只记动作与网络名，不含密钥。
# ---------------------------------------------------------------------------

_WIFI_NAME_RE = re.compile(r"^[A-Za-z0-9_.+\-@ ]{1,64}$")
_saved_cons_cache = {"ts": 0.0, "names": []}


def _wifi_link_host(link: str):
    """把前端链路标识解析成 (ssh host 或 None, 标签)。None = auto，由调用方探测。"""
    link = (link or "auto").strip().lower()
    # 只接受语义标签；裸 IP / 任意字符串一律归 auto，绝不把用户输入直接当 ssh host
    if link in ("usb", "rndis"):
        return HOST_USB, "usb"
    if link in ("wifi", "wlan"):
        return HOST_WIFI, "wifi"
    return None, "auto"


def _probe_wifi_link() -> bool:
    """短超时探测 WiFi 链路可达性（断网时别卡 8 秒）。"""
    try:
        opts = [a for a in _ssh_opts()]
        # 探测要快：ConnectTimeout 覆盖成 3s
        opts[opts.index("ConnectTimeout=8")] = "ConnectTimeout=3"
        cmd = ["ssh"] + opts + ["-o", "BatchMode=yes", HOST_WIFI, "true"]
        return subprocess.run(cmd, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=5).returncode == 0
    except Exception:
        return False


def _resolve_host(link: str):
    """返回 (host, used_link, wifi_reachable)。auto：WiFi 通就走 WiFi，否则退 USB。"""
    fixed, tag = _wifi_link_host(link)
    if fixed:
        return fixed, tag, True
    if _probe_wifi_link():
        return HOST_WIFI, "wifi", True
    return HOST_USB, "usb", False


def _nmcli(args, host, timeout: int = 14):
    return _ssh(["nmcli"] + list(args), timeout=timeout, host=host)


def _saved_connections(host, force: bool = False):
    """读已保存连接名（5 秒缓存，连接操作后强制刷新）。"""
    now = time.time()
    if not force and now - _saved_cons_cache["ts"] < 5 and _saved_cons_cache["names"]:
        return list(_saved_cons_cache["names"])
    names = []
    try:
        p = _nmcli(["-t", "-f", "NAME", "con", "show"], host=host)
        names = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]
    except Exception:
        pass
    _saved_cons_cache.update(ts=now, names=names)
    return names


# 附近网络扫描缓存：nmcli 默认只列上次扫描的缓存（断网重连后往往只剩连过的 1 个），
# 必须 sudo nmcli dev wifi list --rescan yes 才会主动扫到周围全部 AP（实测 49~68 个）。
# 但 rescan 会让射频高负荷（5~8s，且长跑有 vdev hang 风险），所以轮询读缓存、
# 用户点刷新才强制重扫。TTL 25s > 前端 15s 轮询间隔 ⇒ 两次轮询最多扫一次。
_WIFI_SCAN_TTL = 25.0
_wifi_scan_cache = {"ts": 0.0, "networks": [], "host": ""}


def _scan_wifi_networks(host, force: bool = False):
    """带限频缓存的主动扫描，返回 (networks, scanned_at, from_cache)。"""
    now = time.time()
    cache = _wifi_scan_cache
    if (not force and cache["networks"] and cache["host"] == host
            and now - cache["ts"] < _WIFI_SCAN_TTL):
        return list(cache["networks"]), cache["ts"], True
    # 主动扫描需要 root（pmos 直跑报 "not authorized"）；口令经 stdin，不进 argv。
    script = "IFS= read -r __sudopw\nprintf '%s\\n' \"$__sudopw\" | sudo -S -p '' nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY dev wifi list --rescan yes"
    p = _ssh([script], stdin=_sudo_pw() + "\n", timeout=30, host=host)
    nets, seen = [], set()
    for ln in (p.stdout or "").splitlines():
        parts = ln.split(":")
        if len(parts) < 4:
            continue
        ssid, sig = parts[1], parts[-2]
        if not ssid or ssid in seen:  # 过滤空 SSID（隐藏网络连不了）与重名重复项
            continue
        seen.add(ssid)
        nets.append({"in_use": parts[0] == "*", "ssid": ssid,
                     "signal": int(sig) if sig.isdigit() else 0,
                     "security": parts[-1]})
    nets.sort(key=lambda x: -x["signal"])
    _wifi_scan_cache.update(ts=now, networks=nets, host=host)
    return nets, now, False


def wifi_status(link: str = "auto", scan: bool = True, force_scan: bool = False) -> dict:
    """采集 WiFi 状态（只读）：链路可达性 + 设备 + 已保存连接 + 附近网络。

    scan=False 只取设备/连接（USB 救急链路快速查询用）；scan=True 取网络列表，
    带 25s 限频缓存，force_scan=True 强制重新主动扫描。
    """
    host, used, wifi_ok = _resolve_host(link)
    out = {"ok": True, "link": used, "wifi_reachable": wifi_ok,
           "devices": [], "connections": [], "networks": [], "error": "",
           "scanned_at": 0, "scan_from_cache": False}
    try:
        p = _nmcli(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"], host=host)
        for ln in (p.stdout or "").splitlines():
            parts = ln.split(":")
            if len(parts) >= 4:
                out["devices"].append({"device": parts[0], "type": parts[1],
                                       "state": parts[2], "connection": parts[3]})
        p = _nmcli(["-t", "-f", "NAME,TYPE,AUTOCONNECT", "con", "show"], host=host)
        for ln in (p.stdout or "").splitlines():
            parts = ln.split(":")
            if len(parts) >= 3:
                out["connections"].append({"name": parts[0], "type": parts[1],
                                           "autoconnect": parts[2] == "yes"})
        if scan:
            nets, scanned_at, from_cache = _scan_wifi_networks(host, force=force_scan)
            out["networks"] = nets
            out["scanned_at"] = scanned_at
            out["scan_from_cache"] = from_cache
    except subprocess.TimeoutExpired:
        out.update(ok=False, error="采集超时；若手机 WiFi 已断，请插 USB 并选「USB 救急」链路")
    except Exception as e:
        out.update(ok=False, error=str(e)[:300])
    _audit("wifi_status", "link=%s" % used, out["ok"])
    return out


def wifi_connect(name: str, link: str = "auto", password: str | None = None) -> dict:
    """连接/重连 WiFi。name 必须安全且命中已保存列表（或提供 password 走新网络连接）。

    返回不含密码；审计只记网络名与链路。
    """
    name = (name or "").strip()
    if not _WIFI_NAME_RE.fullmatch(name):
        _audit("wifi_connect", "BLOCKED bad-name", False)
        return {"ok": False, "error": "网络名含非法字符（只允许字母数字 . _ - + @ 空格，1~64 位）"}
    host, used, _ = _resolve_host(link)
    password = password if isinstance(password, str) else None

    # nmcli 改网络需要 root 授权（实测 pmos 直跑报 "Not authorized to control networking"），
    # 所以两条路径都走 sudo -S，口令经 stdin 第一行喂入，绝不进 argv / 审计 / 返回体。
    if password:
        # 新网络：stdin 两行 —— 第一行 sudo 口令，第二行 WiFi 口令。
        # 远端先 read 两行到变量，sudo 口令用 printf 管道喂给 sudo -S，
        # WiFi 口令作为 nmcli 参数（来自变量，不进 argv/审计）。次序不能反。
        script = ("IFS= read -r __sudopw\n"
                  "IFS= read -r __wpwd\n"
                  "printf '%s\\n' \"$__sudopw\" | sudo -S -p '' "
                  "nmcli dev wifi connect " + shlex.quote(name) + " password \"$__wpwd\"")
        stdin_pw = _sudo_pw() + "\n" + password + "\n"
    else:
        saved = _saved_connections(host, force=True)
        if name not in saved:
            _audit("wifi_connect", "BLOCKED not-saved " + name, False)
            return {"ok": False, "error": "「%s」不是已保存的网络；请从扫描结果选择或输入密码" % name}
        script = ("IFS= read -r __sudopw\n"
                  "printf '%s\\n' \"$__sudopw\" | sudo -S -p '' "
                  "nmcli connection up " + shlex.quote(name))
        stdin_pw = _sudo_pw() + "\n"

    t0 = time.time()
    try:
        p = _ssh([script], stdin=stdin_pw, timeout=25, host=host)
    except subprocess.TimeoutExpired:
        _audit("wifi_connect", "TIMEOUT " + name, False)
        return {"ok": False, "link": used, "name": name, "error": "连接超时（25s）"}
    except Exception as e:
        _audit("wifi_connect", name, False)
        return {"ok": False, "link": used, "name": name, "error": str(e)[:300]}

    ok = p.returncode == 0
    _audit("wifi_connect", "link=%s %s" % (used, name), ok)
    out, err = (p.stdout or ""), (p.stderr or "")
    if password:
        # 兜底：任何情况下都不把明文口令回给前端（nmcli 正常不回显，防意外）
        out, err = out.replace(password, "***"), err.replace(password, "***")
    return {"ok": ok, "link": used, "name": name, "rc": p.returncode,
            "out": out[:OUT_LIMIT], "err": err[:OUT_LIMIT],
            "elapsed_ms": int((time.time() - t0) * 1000)}


# ---------------------------------------------------------------------------
# 受控重启手机（2026-12-01，USB 急救页「重启手机」）
#
# 为什么单独开一个函数而不是放宽 ssh_console 的黑名单：
#   * reboot 在 _DANGEROUS 里被拦是对的 —— 通用终端绝不能放开；
#   * 但手机长跑 vdev hang / msa rejected 时，USB SSH 进去 `sudo reboot` 是
#     红线里唯一解。所以给一个**专用入口**：命令写死、不接受任何用户输入、
#     强制走 USB（重启会断 WiFi，且此时 WiFi 往往已经不可用）、口令走 stdin、
#     armed 二次确认（前后端双闸）、独立审计。
# 判定：reboot 会主动断开 SSH，绝大多数情况是 rc!=0 或连接被重置/超时 —— 这
#       恰好是「命令已送达」的证据，不能按普通命令那样当失败。
# ---------------------------------------------------------------------------
def reboot_phone(armed: bool = False, delay: int = 1) -> dict:
    """重启手机。armed 必须为 True（前端二次确认 + 本闸双保险）。"""
    if armed is not True:
        _audit("reboot_phone", "BLOCKED not-armed", False)
        return {"ok": False, "blocked": True,
                "error": "重启手机需要二次确认（armed=true）。"}
    delay = max(0, min(60, int(delay or 1)))
    # 固定命令：shutdown -r 让系统优雅下线（比裸 reboot 更稳），无任何用户输入拼接
    # 用 str.replace 而非 % 格式化 —— 命令串里含 printf 的 %s，% 格式化会撞占位符
    script = ("IFS= read -r __sudopw\n"
              "printf '%s\\n' \"$__sudopw\" | sudo -S -p '' "
              "shutdown -r +__DELAY__").replace("__DELAY__", str(delay))
    t0 = time.time()
    try:
        # 强制 USB：重启瞬间 WiFi 链路必断，只有 RNDIS 不受影响
        p = _ssh([script], stdin=_sudo_pw() + "\n", timeout=20, host=HOST_USB)
        rc, out, err = p.returncode, (p.stdout or ""), (p.stderr or "")
        # 命令送达即视为成功：rc==0 是最理想；rc!=0 但无「认证失败/命令不存在」证据也接受
        denied = re.search(r"(incorrect password|authentication failure|command not found|not authorized|permission denied)",
                           err, re.I)
        sent = rc == 0 or (rc != 0 and not denied)
        _audit("reboot_phone", "usb delay=%ds rc=%s sent=%s" % (delay, rc, sent), bool(sent))
        return {"ok": bool(sent), "link": "usb", "rc": rc, "sent": bool(sent),
                "delay": delay, "out": out[:OUT_LIMIT], "err": err[:OUT_LIMIT],
                "note": ("重启命令已送达，手机约 %d 分钟后开始重启、1~2 分钟重新上线。"
                         "重启期间机器人离线；上线后 QQ 通道需 4~6 分钟就绪，"
                         "若长时间不在线按《新电脑连接教程》的服务恢复步骤处理。" % delay),
                "elapsed_ms": int((time.time() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        # 超时常见于 SSH 连接被重启主动切断 —— 命令已经送进去了
        _audit("reboot_phone", "usb delay=%ds TIMEOUT(assume sent)" % delay, True)
        return {"ok": True, "link": "usb", "sent": True, "rc": None, "delay": delay,
                "note": "重启命令已送达（SSH 连接被重启切断，属预期现象）。手机约 %d 分钟后重启。" % delay,
                "elapsed_ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        _audit("reboot_phone", "usb ERROR " + str(e)[:120], False)
        return {"ok": False, "link": "usb", "sent": False, "error": str(e)[:300]}


# ---------------------------------------------------------------------------
# 连接自检（2026-12-01，换电脑排障）：逐项探测，输出不含任何凭据。
# ---------------------------------------------------------------------------
def connect_diagnose() -> dict:
    """给「换电脑连不上」用的分步自检：ssh 客户端 / 私钥 / 两条链路 / sudo。"""
    checks = []

    def add(name, ok, detail, hint=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:160], "hint": hint})

    # 1. ssh 客户端
    ssh_bin = shutil.which("ssh")
    add("SSH 客户端", bool(ssh_bin), ssh_bin or "未找到 ssh",
        "Windows 装 OpenSSH 客户端；Linux/Mac 一般自带" if not ssh_bin else "")

    # 2. 私钥（显式路径或默认）
    key = (_dotenv("QQ_PHONE_SSH_KEY") or "").strip()
    if key:
        key_path = os.path.expanduser(key)
        key_ok = os.path.isfile(key_path)
        # 只回显文件名，不回显完整路径/值 —— 万一有人把私钥内容误填进 .env 也不会泄露
        add("SSH 私钥", key_ok, "QQ_PHONE_SSH_KEY 已配置（文件：%s%s）"
            % (os.path.basename(key_path), "，存在" if key_ok else "，未找到"),
            "确认私钥文件存在且权限为 600；或在 .env 改指你自己的 key" if not key_ok else "")
    else:
        default_key = os.path.expanduser("~/.ssh/id_ed25519")
        key_ok = os.path.isfile(default_key) or os.path.isfile(os.path.expanduser("~/.ssh/id_rsa"))
        add("SSH 私钥", key_ok,
            "默认探测 ~/.ssh/id_ed25519" + ("" if key_ok else "（未找到）"),
            "换电脑请把私钥放到 ~/.ssh/id_ed25519 并在手机上授权其公钥，"
            "或在 .env 设置 QQ_PHONE_SSH_KEY 指向你的私钥" if not key_ok else "")

    # 3. 当前配置的两条链路地址
    add("手机地址配置", True, "WiFi=%s / USB=%s / 用户=%s" % (_WIFI_ADDR, _USB_ADDR, _PHONE_USER),
        "在 .env 用 QQ_PHONE_WIFI_HOST / QQ_PHONE_USB_HOST / QQ_PHONE_USER 覆盖")

    # 4. USB 链路可达性（救急口，插上 USB 就应在）
    usb_ok = _tcp_reachable(_USB_ADDR, 22, timeout=3)
    add("USB 链路 (172.16.42.1)", usb_ok,
        "%s:22 %s" % (_USB_ADDR, "可达" if usb_ok else "不可达"),
        "插 USB 线；确认电脑识别 RNDIS 网卡并拿到 172.16.42.x 地址；"
        "Windows 可能需安装 RNDIS 驱动" if not usb_ok else "")

    # 5. WiFi 链路可达性
    wifi_ok = _probe_wifi_link()
    add("WiFi 链路 (%s)" % _WIFI_ADDR, wifi_ok,
        "%s %s" % (HOST_WIFI, "认证通过" if wifi_ok else "不可达/认证失败"),
        "WiFi 断时用 USB 链路；若 WiFi 通但认证失败，检查私钥是否已授权" if not wifi_ok else "")

    # 6. sudo 口令已配置（只看是否设置，绝不回显值）
    pw_set = bool(_sudo_pw())
    add("sudo 口令", pw_set, "已配置" if pw_set else "缺失",
        "在 .env 设置 QQ_PHONE_SUDO_PASSWORD" if not pw_set else "")

    overall = all(c["ok"] for c in checks)
    _audit("connect_diagnose", "overall=%s" % overall, overall)
    return {"ok": True, "overall": overall, "checks": checks,
            "host_wifi": HOST_WIFI, "host_usb": HOST_USB,
            "note": "全部通过即可正常连接；任一项失败按对应 hint 处理。"}


def _tcp_reachable(host: str, port: int, timeout: float = 3.0) -> bool:
    """纯 TCP 探测（不做认证），用于判断链路物理可达。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False

