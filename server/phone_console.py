# -*- coding: utf-8 -*-
"""phone_console.py — SnowLuma 控制台前端适配服务（独立端口 8097）

目的：复用第三方 SnowLuma WebUI 的前端（混淆构建产物，data/snowluma_dist/），
用我们自己的手机生产数据源（phone_status / phone_ops）喂给它要的 /api/* 契约。
前端静态资源在 data/snowluma/dist/（命中 200KB 门禁的 dist/ 跳过规则）。
前端一行不改（保真）；所有语义差异在这里抹平。

设计红线：
  * 只读手机数据；不写手机、不重启服务、不碰 QQ 登录/EULA。
  * 数据源统一走 server.phone_status / server.phone_ops（单一来源，不新开 SSH 逻辑）。
  * 本地单人工具：登录用一个固定 token 放行，无真实鉴权诉求。
  * 仅绑定 127.0.0.1，不暴露到局域网。

运行： python server/phone_console.py   （或用 launcher 后台持有）
"""
from __future__ import annotations

import http.server
import socketserver
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DIST = BASE / "data" / "snowluma" / "dist"
PORT = int(os.environ.get("PHONE_CONSOLE_PORT", "8097"))
TOKEN = "local-phone-console-token"

# 前端「服务端日志级别」下拉的当前值（只影响手机端 bot 的 NoneBot LOG_LEVEL 展示，
# 这里不做真改：改手机服务端日志级别需要重启生产服务，属于控制台不该做的事）。
_LOG_LEVEL = {"level": "info"}

# 让 import 能找到 server 包
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _ensure_dist() -> bool:
    """前端 dist 随仓库分发（.gitignore 对 data/snowluma/dist/ 有例外规则）。

    早期版本会从 SnowLuma Docker 镜像自动提取——用户明确反对"还要装 Docker"，
    已改为直接入库：clone 即有，零 Docker、零提取、零额外依赖。
    """
    if (DIST / "index.html").is_file():
        return True
    print("[phone_console] FATAL: 前端文件缺失: %s" % DIST)
    print("  该目录随 git 分发；若缺失请执行: git checkout -- data/snowluma/dist")
    return False


def _status() -> dict:
    from server.phone_status import collect_phone_status
    return collect_phone_status()


def _history(limit: int) -> dict:
    from server.phone_status import history
    return history(limit)


# ---------- 外观配置持久化（让主题选择刷新后还在） ----------
_UI_FILE = BASE / "data" / "snowluma" / "ui.json"


def _ui_config() -> dict:
    try:
        with open(_UI_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _ui_save(obj) -> dict:
    if not isinstance(obj, dict):
        return _ui_config()
    cur = _ui_config()
    cur.update(obj)
    try:
        _UI_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(_UI_FILE, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return cur


# ---------- 数据映射：我们的手机状态 -> SnowLuma 契约 ----------

def _distro(d: dict) -> str:
    model = (d.get("model") or "").replace("\x00", "").strip()
    kernel = (d.get("kernel") or "").replace("\x00", "").strip()
    if model and kernel:
        return f"{model} · {kernel.split()[0] if kernel else ''}".strip(" ·")
    return model or kernel or "postmarketOS"


def map_status(d: dict) -> dict:
    """GET /api/status —— 顶层服务健康。"""
    ok = bool(d.get("ok"))
    return {
        "ok": ok,
        "authenticated": True,
        "version": "phone-console-1.0",
        "uptime": d.get("uptime_s") or 0,
        "hostname": d.get("hostname") or "sagit",
        "platform": "linux",
    }


def map_system(d: dict) -> dict:
    """GET /api/system —— 主机资源 / 运行时（overview 依赖 richest 结构）。"""
    per_core = d.get("cpu_per_core_mhz") or []
    cpu_average = d.get("cpu_percent")
    load1 = d.get("load1") or 0.0
    load5 = d.get("load5") or 0.0
    load15 = d.get("load15") or 0.0
    mem_total = d.get("mem_total_mb") or 0
    mem_used = d.get("mem_used_mb") or 0
    mem_free = d.get("mem_free_mb") or 0
    mem_pct = d.get("mem_percent") or 0.0
    wlan = d.get("wlan0") or {}
    return {
        "cpu": {
            "model": d.get("compatible") or _distro(d) or "MSM8998",
            "cores": d.get("cpu_cores") or len(per_core) or 8,
            "usage": cpu_average if cpu_average is not None else 0.0,
            "average": cpu_average if cpu_average is not None else 0.0,
            "freqMHz": d.get("cpu_freq_mhz"),
            "freqMaxMHz": d.get("cpu_freq_max_mhz"),
            "governor": d.get("cpu_governor"),
            "loadAvg": [load1, load5, load15],
            "perCore": per_core,
        },
        "memory": {
            "total": int(mem_total * 1048576),
            "used": int(mem_used * 1048576),
            "free": int(mem_free * 1048576),
            "usage": mem_pct,
            "usagePercent": mem_pct,
            "available": int((d.get("mem_avail_mb") or 0) * 1048576),
            "buffers": int((d.get("mem_buffers_mb") or 0) * 1048576),
            "cached": int((d.get("mem_cached_mb") or 0) * 1048576),
        },
        "disk": {
            "total": int((d.get("disk_total_gb") or 0) * 1073741824),
            "used": int((d.get("disk_used_gb") or 0) * 1073741824),
            "usage": d.get("disk_percent") or 0.0,
        },
        "runtime": {
            "pid": d.get("bot_pid"),
            "rss": int(mem_used * 1048576),
            "heapUsed": 0, "heapTotal": 0, "external": 0,
            "lowIntegrity": False,
        },
        "systemInfo": {"ready": bool(d.get("ok")), "error": None if d.get("ok") else d.get("error")},
        "distro": _distro(d),
        "archLabel": "aarch64",
        "hostname": d.get("hostname") or "sagit",
        "uptime": d.get("uptime_s") or 0,
        # 前端 overview 的「运行时长」卡片读 system.processUptime；缺失会显示 0 秒，
        # 即使 bot 已连续运行数小时。取自 /proc/<pid>/stat starttime 的真实进程时长。
        "processUptime": d.get("bot_uptime_s") or 0,
        "kernel": d.get("kernel"),
        "localTime": d.get("local_time"),
        "platform": "linux",
        "arch": "arm64",
        "nodeVersion": "phone-console",
        "network": {
            "rxMbps": wlan.get("rx_mb"), "txMbps": wlan.get("tx_mb"),
            "ip": wlan.get("ip"), "mac": wlan.get("mac"),
        },
        "os": {},
    }


def bot_identity(d: dict) -> dict:
    """生产 bot 的真实身份（来自手机 .env，非硬编码）。"""
    return d.get("bot_identity") or {}


def active_uin(d: dict) -> str:
    """当前实际服务群的账号 UIN —— 官方通道启用时是 APPID，否则是 BOT_UIN。"""
    return str(bot_identity(d).get("active_uin") or "")


def map_qq_list(d: dict) -> list:
    """GET /api/qq-list —— 官方 bot 作为一个"在线账号"展示。UIN 取真实值。"""
    pid = d.get("bot_pid")
    uin = active_uin(d)
    return [{
        "user_id": uin,
        "uin": uin,
        "nickname": "官方机器人" if bot_identity(d).get("official_enable") else "QQ 机器人",
        "remark": "生产",
        "online": bool(pid),
        "status": "在线" if pid else "离线",
    }]


def map_processes(d: dict) -> list:
    """GET /api/processes —— 把手机端 remoteproc/bot 映射成"进程"。"""
    items = []
    for r in (d.get("remoteprocs") or []):
        name = r.get("name") or "?"
        state = r.get("state") or ""
        items.append({
            "id": name, "pid": None, "name": name,
            "label": {"mpss": "Modem", "slpi": "Sensor", "adsp": "Audio"}.get(name[:4], name),
            "loaded": state == "running", "state": state,
            "injectable": False, "qq": "",
        })
    if d.get("bot_pid"):
        items.append({
            "id": "qq-bridge", "pid": d["bot_pid"], "name": "qq-bridge",
            "label": "官方 Bot", "loaded": True, "state": "running",
            "injectable": False, "qq": active_uin(d),
        })
    return items


def map_connections(d: dict) -> list:
    """GET /api/connections —— OneBot 连接状态（这里映射为手机端点健康）。"""
    wlan = d.get("wlan0") or {}
    wifi_ok = bool(wlan.get("up"))
    dmesg = d.get("dmesg") or {}
    anomaly = any((v or 0) > 0 for v in dmesg.values())
    cfg = d.get("onebot_config") or {}
    endpoint_port = cfg.get("port") or (bot_identity(d).get("port"))
    endpoint_ip = (wlan.get("ip") or "192.168.0.50")
    adapters = [
        {"name": "WiFi 生产端点", "status": "ok" if wifi_ok else "error",
         "transport": "TCP", "endpoint": "http://%s:%s" % (endpoint_ip, endpoint_port)},
        {"name": "WiFi 健康", "status": "warn" if anomaly else "ok",
         "transport": "dmesg", "endpoint": "amsdu/recovered/vdev"},
    ]
    return [{
        "id": "phone", "uin": active_uin(d),
        "nickname": "官方机器人" if bot_identity(d).get("official_enable") else "QQ 机器人",
        "type": "OneBot v11", "online": wifi_ok and bool(d.get("bot_pid")),
        "databaseMigration": {"phase": "complete"},
        "adapters": adapters,
    }]


# ---------- OneBot 协议端点配置：把手机真实 .env 映射成前端契约 ----------
# 前端 api-CBg-YqKK.js 的 Yt() 校验：response.config 必须是非数组 object，字段：
#   networks.{httpServers,httpClients,wsServers,wsClients}  (数组，每项带 messageFormat/reportSelfMessage)
#   statusCommand{enabled,swallow,cooldownSeconds,trigger}
#   messageFormat 'array'|'string'  reportSelfMessage bool
#   historySync{enabled bool}  notifications{channelIds:[]}
# 手机生产拓扑（bot.py 文件头 + .env）：NoneBot OneBot V11 适配器 = 反向 WS 服务端，
# HOST/PORT 来自 .env，access_token 来自 ONEBOT_V11_ACCESS_TOKEN（脱敏展示）。
# 官方 QQ 通道另走 nonebot-adapter-qq（OFFICIAL_APPID），不属于 OneBot network。

def map_bot_config(d: dict) -> dict:
    """GET /api/config/<uin> -> response.config，全部取自手机真实采集。"""
    cfg = d.get("onebot_config") or {}
    ident = bot_identity(d)
    host = cfg.get("host") or "0.0.0.0"
    port = cfg.get("port") or 8081
    token_masked = cfg.get("token_masked") or ""
    # 反向 WS 服务端：等待 NapCat/客户端连上来；path 是 bot.py 既定的 /onebot/v11/ws
    ws_server = {
        "name": "onebot-v11-reverse-ws",
        "host": host,
        "port": port,
        "path": "/onebot/v11/ws",
        "role": "Api",
        "accessToken": token_masked,
        "enableWebSocket": True,
        "messageFormat": "array",
        "reportSelfMessage": False,
    }
    return {
        "networks": {
            "httpServers": [],
            "httpClients": [],
            "wsServers": [ws_server],
            "wsClients": [],
        },
        "messageFormat": "array",
        "reportSelfMessage": False,
        "statusCommand": {
            "enabled": False, "swallow": False,
            "cooldownSeconds": 5, "trigger": "#sl",
        },
        # 以下两项手机 qq_bridge 无对应能力：明确 false / 空，不伪造开关
        "historySync": {"enabled": False},
        "notifications": {"channelIds": []},
    }


def config_response(d: dict) -> dict:
    """GET /api/config/<uin> 的完整响应体。附带只读说明，前端 save 会据此提示。"""
    return {
        "config": map_bot_config(d),
        "readOnly": True,
        "source": "phone:/home/pmos/qq_bridge/.env",
        "uin": active_uin(d),
        "note": "配置来自手机生产 .env（只读）；修改需 SSH 到手机改 .env 后重启 qq-bridge",
    }


# ---------- 头像：按真实 UIN 拉 QQ 头像，绝不硬编码 ----------
_AVATAR_CACHE = {"uin": None, "body": None, "ctype": None, "t": 0.0}
_AVATAR_TTL = 3600.0  # 头像不常变，缓存 1 小时，避免每页刷新打 QQ CDN


def fetch_avatar(uin: str) -> tuple:
    """(content_type, body) —— 真 UIN 拉 QQ 头像；失败给确定性占位图（不硬编码某张图）。"""
    now = time.time()
    if _AVATAR_CACHE["uin"] == uin and _AVATAR_CACHE["body"] and now - _AVATAR_CACHE["t"] < _AVATAR_TTL:
        return _AVATAR_CACHE["ctype"], _AVATAR_CACHE["body"]
    ctype, body = None, None
    if uin.isdigit():
        for url in ("https://q.qlogo.cn/g?b=qq&nk=%s&s=100" % uin,
                    "https://q1.qlogo.cn/g?b=qq&nk=%s&s=100" % uin):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=6) as r:
                    b = r.read()
                    ct = r.headers.get("Content-Type") or "image/jpeg"
                if b and b[:2] == b"\xff\xd8":  # JPEG magic
                    ctype, body = "image/jpeg", b
                    break
            except Exception:
                continue
    if body is None:
        # 真实拉取失败：按 UIN 生成确定性占位（非硬编码固定图，非 SPA HTML）
        import hashlib as _hl
        hue = int(_hl.sha1(uin.encode("utf-8", "ignore")).hexdigest()[:6], 16) % 360
        label = (uin[-2:] if uin else "?")
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
               '<rect width="100" height="100" fill="hsl(%d,55%%,45%%)"/>'
               '<text x="50" y="50" font-size="34" fill="#fff" '
               'text-anchor="middle" dominant-baseline="central">%s</text></svg>' % (hue, label))
        ctype, body = "image/svg+xml", svg.encode("utf-8")
    _AVATAR_CACHE.update(uin=uin, body=body, ctype=ctype, t=now)
    return ctype, body


# ---------- 日志：原始行 -> 前端结构化条目 ----------
# 前端契约（逆向 logs-page-*.js / api-*.js 所得，缺一不可）：
#   GET  /api/logs?limit=N  -> {"list":[{time,level,scope,message,line,id}]}   ← 读 list，不是 lines
#   GET  /api/logs/level    -> {"level":"info"}
#   POST /api/logs/level    -> {"ok":true,"level":<新级别>}
#   SSE  /api/logs/stream   -> 每条一个 {"time","level","scope","message","line","id"}
#   level 必须是小写且属于 ['trace','debug','info','success','warn','error']，
#   否则前端 `q.has(t.level)` 过滤会把它整条丢掉（表现就是"0/1 条"）。
#   scope/message 必须是字符串（前端直接 .toLowerCase()，None 会抛异常）。
#   条目带稳定 id：前端按 id 去重，重连不会重复堆叠。
#
# 手机端四类日志格式统一在这里归一：
#   A) service.log / nonebot : 11-22 09:39:56 [INFO] nonebot | QQ | Bot ... connected
#                              （续行无时间戳，如 "[qq_bridge] official_event_arrived ..."）
#   B) qq_bridge.log / error : 2026-11-22 09:10:20 WARNING [qq_bridge] event=watch_git_failed ...
#   C) /var/log/messages     : Nov 22 02:00:05 sagit daemon.info pam_openrc[pmos][32531]: 3 sessions
#   D) qq_conn_events.log    : 2026-11-22 09:39:47  ALIVE   sid=0  up=0s(0s) ...
#   E) dmesg                 : [   18.564121] wlan0: link becomes ready

_LEVELS = ("trace", "debug", "info", "success", "warn", "error")
# 展示级别下限的排序（success 是 info 的成功态着色，同档）
_LEVEL_ORDER = {"trace": 0, "debug": 1, "info": 2, "success": 2, "warn": 3, "error": 4}
_LEVEL_MAP = {
    "TRACE": "trace", "DEBUG": "debug", "INFO": "info", "SUCCESS": "success",
    "WARN": "warn", "WARNING": "warn", "ERROR": "error", "ERR": "error",
    "CRITICAL": "error", "CRIT": "error", "FATAL": "error", "ALERT": "error",
    "EMERG": "error", "NOTICE": "info", "PANIC": "error",
}

_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

# A) "11-22 09:39:56 [INFO] rest"
_RE_A = re.compile(
    r"^(?P<mon>\d{2})-(?P<day>\d{2}) (?P<hms>\d{2}:\d{2}:\d{2})\s+"
    r"\[(?P<lv>[A-Z]{3,8})\]\s*(?P<rest>.*)$")
# B) "2026-11-22 09:10:20 WARNING rest"
_RE_B = re.compile(
    r"^\d{4}-(?P<mon>\d{2})-(?P<day>\d{2}) (?P<hms>\d{2}:\d{2}:\d{2})\s+"
    r"(?P<lv>TRACE|DEBUG|INFO|SUCCESS|WARN|WARNING|ERROR|CRITICAL|FATAL|NOTICE)\b\s*(?P<rest>.*)$")
# C) "Nov 22 02:00:05 sagit daemon.info ..."（无年份，按当年处理）
_RE_C = re.compile(
    r"^(?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d{1,2}) (?P<hms>\d{2}:\d{2}:\d{2}) "
    r"(?P<host>\S+) (?P<fac>[A-Za-z0-9_\-]+)\.(?P<lv>[a-z]+)\s*:?\s*(?P<rest>.*)$")
# D) "2026-11-22 09:39:47  ALIVE ..." —— 有时间无级别
_RE_D = re.compile(
    r"^\d{4}-(?P<mon>\d{2})-(?P<day>\d{2}) (?P<hms>\d{2}:\d{2}:\d{2})\s+(?P<rest>.*)$")
# E) "[   18.564121] msg" —— dmesg 相对时间
_RE_E = re.compile(r"^\s*\[\s*(?P<sec>\d+\.\d+)\]\s*(?P<rest>.*)$")


def _ts(mon: str, day: str, hms: str) -> str:
    """归一成 'MM-DD HH:MM:SS'（同一年内可直接做字符串排序）。"""
    try:
        return "%02d-%02d %s" % (int(mon), int(day), hms)
    except (TypeError, ValueError):
        return ""


def _split_scope(rest: str, default: str):
    """从 'scope | msg' 或 '[scope] msg' 里拆出 (scope, message)。"""
    rest = (rest or "").strip()
    if rest.startswith("["):
        m = re.match(r"^\[([^\]\s]{1,40})\]\s*(.*)$", rest)
        if m:
            return m.group(1), m.group(2).strip()
    if "|" in rest:
        sc, msg = rest.split("|", 1)
        sc = sc.strip()
        if 0 < len(sc) <= 40 and " " not in sc:
            return sc, msg.strip()
    return default, rest


def parse_log_line(text: str, source: str = "phone", prev_time: str = "") -> dict:
    """单行 -> 前端条目。解析不出级别时按 info，保证永不被前端过滤掉。"""
    line = text.rstrip("\r\n")
    time_str, level, rest = "", "info", line.strip()

    m = _RE_A.match(line) or _RE_B.match(line)
    if m:
        time_str = _ts(m.group("mon"), m.group("day"), m.group("hms"))
        level = _LEVEL_MAP.get((m.group("lv") or "").upper(), "info")
        rest = m.group("rest")
    else:
        m = _RE_C.match(line)
        if m:
            mon = _MONTHS.get(m.group("mon"))
            time_str = _ts(str(mon), m.group("day"), m.group("hms")) if mon else ""
            level = _LEVEL_MAP.get((m.group("lv") or "").upper(), "info")
            rest = m.group("rest")
        else:
            m = _RE_D.match(line)
            if m:
                time_str = _ts(m.group("mon"), m.group("day"), m.group("hms"))
                rest = m.group("rest")
            else:
                m = _RE_E.match(line)
                if m:
                    time_str = ""  # dmesg 是开机相对时间，冒号列会误导，交给 message
                    rest = "[+%ss] %s" % (m.group("sec"), m.group("rest"))
                    level = "info"

    scope, message = _split_scope(rest, source)
    if not time_str:
        time_str = prev_time  # 续行/无时间戳行沿用上一条，保证分组顺序不乱
    if not level:
        level = "info"
    entry = {
        "time": time_str or "",
        "level": level,
        "scope": scope or source,
        "message": message or "",
        "line": line,
    }
    # 稳定 id：同一行（同 scope 同内容）无论重读几次都相同 -> 前端/SSE 去重
    entry["id"] = hashlib.sha1(
        ("%s\x00%s" % (entry["scope"], line)).encode("utf-8", "ignore")
    ).hexdigest()[:16]
    return entry


# 合并读取带 2.5s 缓存：页面首次加载会同时打 /api/logs 和 SSE，避免双倍 SSH
_CACHE = {"t": 0.0, "key": None, "rows": None, "meta": None}
_CACHE_LOCK = threading.Lock()


def _log_rows(sources, per_source: int):
    """取多个源的日志行，合并排序 + 去重 -> [(sort_key, entry)]。"""
    key = (tuple(sources), per_source)
    now = time.time()
    with _CACHE_LOCK:
        if _CACHE["key"] == key and now - _CACHE["t"] < 2.5 and _CACHE["rows"] is not None:
            return _CACHE["rows"], _CACHE["meta"]

    from server import phone_ops
    # 主通道：HTTP 读手机 logview（不依赖 SSH 进程环境，用户怎么启动都稳）。
    # 失败才回退老 SSH 通道，双保险。
    r = phone_ops.read_logs_multi_http(sources, per_source)
    if not r.get("ok"):
        log.warning("日志 HTTP 通道失败，回退 SSH：%s", r.get("error"))
        r = phone_ops.read_logs_multi(sources, per_source)
    blocks = r.get("blocks") or {}
    rows, seen = [], set()
    for src, text in blocks.items():
        prev = ""
        for ln in (text or "").splitlines():
            if not ln.strip():
                continue
            e = parse_log_line(ln, src, prev)
            if e["time"]:
                prev = e["time"]
            if e["id"] in seen:
                continue  # qq_bridge.log 与 qq_bridge_error.log 内容有重叠，去重
            seen.add(e["id"])
            rows.append((e["time"] or "", e))
    rows.sort(key=lambda kv: kv[0])
    meta = {
        "fileCount": len(blocks) or 1,
        "totalBytes": sum(len(t.encode("utf-8", "ignore")) for t in blocks.values()),
        "perSource": per_source,
        "elapsedMs": r.get("elapsed_ms"),
        "error": None if r.get("ok") else r.get("error"),
        "debug": r.get("debug"),
    }
    # 空结果不缓存（2026-11-24）：启动瞬间 SSH 未就绪时 read_logs_multi 可能
    # 返回全空 blocks，若把空 rows 缓存住，后续请求在缓存窗口内都拿到空 →
    # 前端"请求失败/0 条"。不缓存空，让下一次请求重试直到真正读到日志。
    # 有 error 的结果也不缓存，便于重试自愈。
    if rows and meta.get("error") is None:
        with _CACHE_LOCK:
            _CACHE.update(t=now, key=key, rows=rows, meta=meta)
    else:
        with _CACHE_LOCK:
            _CACHE.update(t=0.0, key=None, rows=None, meta=None)  # 令缓存失效
    return rows, meta


def _pass_level(entry: dict) -> bool:
    """按前端选择的「服务端日志级别」过滤（只影响展示，不动手机端服务）。"""
    floor = _LEVEL_ORDER.get(_LOG_LEVEL.get("level") or "info", 2)
    return _LEVEL_ORDER.get(entry.get("level") or "info", 2) >= floor


def map_logs(sources=None, limit: int = 400) -> dict:
    """GET /api/logs —— 前端读 response.list。"""
    from server import phone_ops
    sources = list(sources or phone_ops.MERGED_SOURCES)
    limit = max(1, min(1500, int(limit)))
    per = max(20, min(400, (limit + len(sources) - 1) // max(1, len(sources))))
    if _LEVEL_ORDER.get(_LOG_LEVEL["level"], 2) > 2:
        per = min(400, per * 4)  # 只看 warn/error 时多拉一些原始行，否则过滤后几乎为空
    rows, meta = _log_rows(sources, per)
    # 先按级别过滤再截尾：否则选了 warn/error 只会剩下"最后 N 行里的几条"
    items = [e for _k, e in rows if _pass_level(e)][-limit:]
    return {
        "list": items,
        "fileCount": meta.get("fileCount", 1),
        "totalBytes": meta.get("totalBytes", 0),
        "level": _LOG_LEVEL["level"],
        # 诊断（2026-11-24）：进程内 SSH 读日志失败时把错误暴露给前端/排查，
        # 正常为 None。曾出现「独立进程读到 97 条、8097 进程内读到空」的怪象。
        "readError": meta.get("error"),
        "elapsedMs": meta.get("elapsedMs"),
        "debug": meta.get("debug"),
        "temporary": {"fileCount": 0, "totalBytes": 0, "activeItemCount": 0},
    }


def map_logs_single(source: str, limit: int = 400) -> dict:
    """指定单一源（?source=xxx）——白名单外的 src 返回空列表 + error。"""
    from server import phone_ops
    if source not in phone_ops.LOG_SOURCES:
        return {"list": [], "fileCount": 0, "totalBytes": 0, "level": "info",
                "error": "未知日志源: %s（可选: %s）" % (source, ", ".join(phone_ops.LOG_SOURCES)),
                "temporary": {"fileCount": 0, "totalBytes": 0, "activeItemCount": 0}}
    limit = max(1, min(500, int(limit)))
    r = phone_ops.read_logs(source, limit)
    text = r.get("text") or ""
    rows, seen, prev = [], set(), ""
    for ln in text.splitlines():
        if not ln.strip():
            continue
        e = parse_log_line(ln, source, prev)
        if e["time"]:
            prev = e["time"]
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        rows.append(e)
    return {
        "list": [e for e in rows if _pass_level(e)][-limit:],
        "fileCount": 1,
        "totalBytes": len(text.encode("utf-8", "ignore")),
        "level": _LOG_LEVEL["level"],
        "error": None if r.get("ok") else r.get("error"),
        "temporary": {"fileCount": 0, "totalBytes": 0, "activeItemCount": 0},
    }


# ---------- HTTP 服务 ----------

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(DIST), **kw)

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _authorized(self) -> bool:
        # Bearer token 或 query token 均可；本地工具，宽松放行
        auth = self.headers.get("Authorization", "")
        if TOKEN in auth or TOKEN in self.path:
            return True
        # 前端首次加载会先探 /api/status，未带 token 也放行读接口
        return True

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if not self._authorized():
            return self._json({"error": "unauthorized"}, 401)

        try:
            # 头像：真实 UIN 拉 QQ 头像。必须在 /api/ 分支与 SPA fallback 之前处理。
            if p.startswith("/avatar/"):
                return self._serve_avatar(p[len("/avatar/"):])
            if p == "/api/status":
                return self._json(map_status(_status()))
            if p == "/api/system":
                return self._json(map_system(_status()))
            m = re.match(r"^/api/config/([^/]+)$", p)
            if m:
                uin = urllib.parse.unquote(m.group(1))
                return self._json(config_response(_status()))
            if p == "/api/qq-list":
                return self._json({"list": map_qq_list(_status())})
            if p == "/api/processes":
                return self._json({"list": map_processes(_status())})
            if p == "/api/connections":
                return self._json({"list": map_connections(_status())})
            if p == "/api/logs/level":
                return self._json({"level": _LOG_LEVEL["level"]})
            if p == "/api/logs/export/trace":
                return self._export_logs()
            if p == "/api/logs/stream":
                return self._sse_logs()
            if p == "/api/logs":
                # 前端只传 limit；source 是给我们自己调 API 用的逃生阀
                source = (q.get("source", [""])[0] or "").strip()
                limit = int(q.get("limit", q.get("lines", ["400"]))[0])
                if source and source != "all":
                    return self._json(map_logs_single(source, limit))
                return self._json(map_logs(None, limit))
            if p == "/api/auth/state":
                return self._json({"authenticated": True, "mustChangePassword": False, "hasPassword": True, "totp": False})
            if p == "/api/notifications/recent":
                return self._json({"list": []})
            if p == "/api/notifications/config":
                # 前端 getConfig() 取 response.config.channels（数组，元素 id/name/enabled…）。
                # 手机 qq_bridge 没有全局通知渠道：明确给空数组，不是漏字段报错。
                return self._json({"config": {"channels": []}})
            if p == "/api/ui":
                return self._json({"config": _ui_config()})
            if p == "/api/ui/public":
                return self._json({"appearance": (_ui_config().get("appearance") or {})})
            if p == "/api/system/settings":
                # 设置页读的是 settings.*；控制台自身没有可改的服务参数，给只读事实
                return self._json({"settings": {
                    "webuiPort": PORT, "webuiHost": "127.0.0.1",
                    "trustProxy": False, "tlsEnabled": False,
                }})
            if p == "/api/debug/actions":
                # 调试页一进页面就读 actions.length；不给就是空白页 + TypeError
                return self._json({"actions": []})
            if p == "/api/history":
                limit = int(q.get("limit", ["60"])[0])
                return self._json(_history(limit))

            if p == "/api/state/stream":
                return self._sse_state()

            if p.startswith("/api/"):
                return self._json({})
        except Exception as e:
            return self._json({"ok": False, "error": str(e)[:300]})

        # SPA fallback：无扩展名路径回 index.html
        if not os.path.splitext(p)[1] and p != "/":
            self.path = "/index.html"
        return super().do_GET()

    def _sse_state(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            d = _status()
            sysd = map_system(d)
            events = [
                {"resource": "qq-list", "data": map_qq_list(d)},
                {"resource": "processes", "data": map_processes(d)},
                {"resource": "connections", "data": map_connections(d)},
                {"resource": "resources", "data": {
                    "cpu": sysd["cpu"], "memory": sysd["memory"],
                    "runtime": sysd["runtime"], "systemInfo": sysd["systemInfo"],
                }},
                {"kind": "status", "status": "已连接"},
            ]
            for ev in events:
                self.wfile.write(("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            # 每 5s 推一次资源刷新
            while True:
                time.sleep(5)
                d = _status(); sysd = map_system(d)
                ev = {"resource": "resources", "data": {
                    "cpu": sysd["cpu"], "memory": sysd["memory"],
                    "runtime": sysd["runtime"], "systemInfo": sysd["systemInfo"],
                }}
                self.wfile.write(("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _sse_logs(self):
        """日志实时流：首帧推当前尾部，之后每 6s 只推**新增**条目（按稳定 id 去重）。

        注意前端是 `fetch` + 自定义 SSE 解析，条目里一旦出现 `type` 字段会被当成事件包丢弃，
        所以这里推的必须是纯日志对象。
        """
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        from server import phone_ops
        sent: dict[str, int] = {}
        try:
            while True:
                try:
                    rows, _meta = _log_rows(list(phone_ops.MERGED_SOURCES), 150)
                except Exception:
                    rows = []
                chunk = [e for _k, e in rows if e["id"] not in sent and _pass_level(e)]
                if chunk:
                    buf = "".join(
                        "data: " + json.dumps(e, ensure_ascii=False) + "\n\n" for e in chunk
                    )
                    self.wfile.write(buf.encode("utf-8"))
                    self.wfile.flush()
                    for e in chunk:
                        sent[e["id"]] = 1
                    if len(sent) > 6000:  # 长时间开着不漏内存，只留最近 2000 个 id
                        for k in list(sent)[:-2000]:
                            sent.pop(k, None)
                else:
                    # SSE 心跳（2026-11-24）：没有新日志时也要 write，否则客户端断开后
                    # 本线程永远停在 sleep，检测不到 BrokenPipe → daemon 线程泄漏，
                    # 累积几十个后 SSH/锁资源被耗光，/api/logs 跑满 20s 超时返回空。
                    # ':' 开头是 SSE 注释帧，前端解析器会忽略，但能立刻暴露断连。
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                time.sleep(6)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _serve_avatar(self, raw: str):
        """GET /avatar/<uin> —— 真实头像或确定性占位，绝不返回 SPA HTML。"""
        uin = urllib.parse.unquote(raw).strip()
        try:
            ctype, body = fetch_avatar(uin)
        except Exception as e:
            ctype, body = "image/svg+xml", (
                '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
                '<rect width="100" height="100" fill="#888"/></svg>').encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, body: str, filename: str):
        b = body.encode("utf-8", "ignore")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _export_logs(self):
        """前端「导出完整 TRACE」按钮：给一份带来源标注的纯文本。"""
        d = map_logs(None, 1500)
        out = [
            "# QQ 官方机器人 · 手机生产控制台日志导出",
            "# 时间(北京时间由手机侧决定)  级别  [来源]  内容",
            "# 导出时间: %s   条目: %d" % (time.strftime("%Y-%m-%d %H:%M:%S"), len(d["list"])),
            "",
        ]
        for e in d["list"]:
            out.append("%-17s %-7s [%s] %s" % (
                e["time"] or "-", (e["level"] or "info").upper(), e["scope"], e["message"]))
        return self._text("\n".join(out) + "\n",
                          "phone-console-%s.log" % time.strftime("%Y%m%d-%H%M%S"))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        p = u.path
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length) if length else b""
        if p == "/api/logs/level":
            # 诚实实现：不改手机端服务（改它得重启生产服务），只改本控制台的展示级别下限。
            try:
                lv = str((json.loads(body.decode("utf-8") or "{}") or {}).get("level") or "info").lower()
            except Exception:
                lv = "info"
            lv = lv if lv in _LEVELS else "info"
            _LOG_LEVEL["level"] = lv
            return self._json({"ok": True, "level": lv})
        if p == "/api/ui":
            try:
                obj = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                obj = {}
            return self._json({"config": _ui_save(obj)})
        if p == "/api/system/settings":
            return self._json({"ok": True, "settings": {
                "webuiPort": PORT, "webuiHost": "127.0.0.1",
                "trustProxy": False, "tlsEnabled": False}})
        if p == "/api/login":
            return self._json({"ok": True, "success": True, "token": TOKEN, "expiresIn": 86400})
        if p == "/api/notifications/config":
            # saveConfig() 读 response.config；只读适配层不写手机，回显当前（空）渠道
            return self._json({"ok": True, "config": {"channels": []}})
        if p == "/api/logout":
            return self._json({"ok": True, "success": True})
        if p == "/api/auth/change-password":
            return self._json({"ok": False, "error": "本地演示模式不支持改密"})
        m = re.match(r"^/api/config/([^/]+)$", p)
        if m:
            # 只读适配层：绝不假装保存成功。真实 config 仍在手机 .env，
            # 返回 saved=false + 明确指引，前端会显示「保存失败：<message>」。
            d = _status()
            return self._json({
                "ok": False, "saved": False,
                "online": bool(d.get("bot_pid")), "applied": False,
                "errors": [{"message": "本地控制台只读，未写入手机配置"}],
                "message": "只读：配置在手机 /home/pmos/qq_bridge/.env，请 SSH 修改后重启 qq-bridge",
                "config": map_bot_config(d),
            })
        return self._json({"ok": True, "success": True})

    def log_message(self, fmt, *a):
        # 静默访问日志，避免刷屏
        pass


class ThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        """浏览器关 iframe / SSE 时 TCP 会被重置，这是常态不是故障。

        socketserver 默认把 ConnectionAborted/Reset/BrokenPipe 打一坨 traceback，
        长时间运行会滚出几万行噪音，真正的问题反而被淹没（2026-11-22 实测
        Playwright 开关页面 4 次就刷了 10KB）。这里只吞这三类，其他异常照常上抛。
        """
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


if __name__ == "__main__":
    if not _ensure_dist():
        print(f"[phone_console] FATAL: 前端 dist 不可用（{DIST}）")
        sys.exit(2)
    print(f"[phone_console] serving {DIST} on http://127.0.0.1:{PORT}")
    with ThreadingServer(("127.0.0.1", PORT), Handler) as srv:
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
