# -*- coding: utf-8 -*-
"""phone_status —— 只读采集手机（sagit / pmOS）实时状态与详尽硬件信息。

设计约束（trust-but-verify / 绝不写手机）：
  * 只走 ssh 执行一段只读 python3 脚本（base64 传码，避开多层引号转义）。
  * 采集脚本只读 /proc /sys、rc-status、ip、dmesg、日志 tail，不含任何写/reboot/服务控制。
  * 超时显式（CLOSE-05），失败返回结构化 {ok:false,error}，不静默、不造假数据。
  * 手机电池/信号节点未暴露 → 明确标 available=false，绝不编造数字。
  * 采集结果落 SQLite 历史（仅本机），供报表/趋势；写库失败不影响采集返回。

采集分组：identity / cpu / memory / storage / thermal / network / soc / kernel / battery / services / wifi_health / bot
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

HOST = "pmos@192.168.0.50"
SSH_TIMEOUT = 18
_CACHE_TTL = 3  # 秒：避免前端多路轮询把 SSH 打爆

# 历史库放主项目 data/ 下（D 盘内，FS-03 合规），只本机读写
_DB_PATH = os.environ.get(
    "PHONE_STATUS_DB",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "phone_status_history.sqlite"),
)

# ---------------------------------------------------------------------------
# 在手机上执行的只读采集脚本：输出单行 JSON。
# 每个字段独立兜底，单个节点缺失不毁掉整包。
# ---------------------------------------------------------------------------
_COLLECT_PY = r'''
import json, os, glob, subprocess, time

def rd(path, default=None):
    try:
        with open(path) as f: return f.read().strip()
    except Exception: return default

def num(path, default=0.0):
    try: return float(rd(path))
    except Exception: return default

def run(cmd, timeout=3):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""

out = {}

# ---- identity ----
out["model"] = (rd("/proc/device-tree/model") or "").strip() or None
compat = rd("/proc/device-tree/compatible")
out["compatible"] = compat.replace("\x00", " ").strip() if compat else None

# ---- cpu ----
def snap():
    line = (rd("/proc/stat") or "").splitlines()
    if not line: return None
    p = line[0].split()[1:]
    v = [float(x) for x in p[:8]]
    return sum(v), v[3] + v[4]
a = snap(); time.sleep(0.25); b = snap()
if a and b and (b[0]-a[0]) > 0:
    out["cpu_percent"] = round(100.0*(1.0-(b[1]-a[1])/(b[0]-a[0])), 1)
else:
    out["cpu_percent"] = None
out["cpu_cores"] = os.cpu_count()
cur = num("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", 0)
maxf = num("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq", 0)
out["cpu_freq_mhz"] = round(cur/1000, 0) if cur else None
out["cpu_freq_max_mhz"] = round(maxf/1000, 0) if maxf else None
out["cpu_governor"] = rd("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
# per-core current frequency (ASCII only: this script is piped via ssh stdin to remote python3)
per_core = []
for f in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")):
    per_core.append(round(num(f, 0)/1000))
out["cpu_per_core_mhz"] = per_core
la = (rd("/proc/loadavg") or "").split()
out["load1"] = float(la[0]) if la else None
out["load5"] = float(la[1]) if len(la) > 1 else None
out["load15"] = float(la[2]) if len(la) > 2 else None
try:
    out["procs_running"] = int(la[3].split("/")[0]) if len(la) > 3 else None
except Exception: out["procs_running"] = None

# ---- memory ----
mi = {}
for ln in (rd("/proc/meminfo") or "").splitlines():
    kv = ln.split(":", 1)
    if len(kv) == 2:
        try: mi[kv[0]] = float(kv[1].strip().split()[0])
        except Exception: pass
def mb(k): return round(mi[k]/1024) if k in mi else None
tot, avail = mi.get("MemTotal"), mi.get("MemAvailable")
out["mem_total_mb"] = mb("MemTotal")
out["mem_avail_mb"] = mb("MemAvailable")
out["mem_free_mb"] = mb("MemFree")
out["mem_buffers_mb"] = mb("Buffers")
out["mem_cached_mb"] = mb("Cached")
out["mem_used_mb"] = round((tot-avail)/1024) if (tot and avail) else None
out["mem_percent"] = round(100.0*(tot-avail)/tot, 1) if (tot and avail) else None
out["swap_total_mb"] = mb("SwapTotal")
out["swap_free_mb"] = mb("SwapFree")

# ---- storage ----
mounts = []
for ln in run(["df", "-k"]).splitlines()[1:]:
    p = ln.split()
    if len(p) >= 6 and p[0].startswith("/dev/"):
        try:
            mounts.append({
                "fs": p[0], "size_gb": round(int(p[1])/1048576, 2),
                "used_gb": round(int(p[2])/1048576, 2),
                "avail_gb": round(int(p[3])/1048576, 2),
                "percent": int(p[4].rstrip("%")), "mount": p[5],
            })
        except Exception: pass
out["mounts"] = mounts
root = next((m for m in mounts if m["mount"] == "/"), None)
out["disk_total_gb"] = root["size_gb"] if root else None
out["disk_used_gb"] = root["used_gb"] if root else None
out["disk_percent"] = root["percent"] if root else None

# ---- thermal (all zones) ----
thermals = []
for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
    name = rd(z.replace("/temp", "/type")) or os.path.basename(os.path.dirname(z))
    v = num(z, -1)
    if v > 0: thermals.append({"name": name, "temp_c": round(v/1000, 1)})
out["thermals"] = thermals
out["temp_c"] = max((t["temp_c"] for t in thermals), default=None)

# ---- network ----
def iface(name):
    d = "/sys/class/net/" + name
    if not os.path.isdir(d): return None
    ipout = run(["ip", "addr", "show", name])
    inet = ""
    for ln in ipout.splitlines():
        if "inet " in ln: inet = ln.strip().split()[1]
    rx = num(d+"/statistics/rx_bytes", 0); tx = num(d+"/statistics/tx_bytes", 0)
    return {
        "mac": rd(d+"/address"), "up": rd(d+"/operstate") == "up",
        "ip": inet.split("/")[0] if inet else None,
        "rx_mb": round(rx/1048576, 1), "tx_mb": round(tx/1048576, 1),
    }
out["wlan0"] = iface("wlan0")
out["usb0"] = iface("usb0")
gw = ""
for ln in run(["ip", "route"]).splitlines():
    if ln.startswith("default "): gw = ln.split()[2]
out["gateway"] = gw or None

# ---- soc / kernel ----
out["kernel"] = (rd("/proc/version") or "").split(" (build)")[0]
# /proc/uptime has two fields ("20450.33 1234.56": up + idle). float() on the
# whole string raises ValueError -> default 0 -> page shows "0 seconds". Take field 1.
out["uptime_s"] = int(float((rd("/proc/uptime", "0 0").split() or ["0"])[0]))
out["hostname"] = rd("/etc/hostname")
try: out["local_time"] = time.strftime("%Y-%m-%d %H:%M:%S %Z")
except Exception: out["local_time"] = None
# Canonical timezone name for the console header (e.g. Asia/Shanghai / UTC+08:00).
# /etc/localtime is a symlink to /usr/share/zoneinfo/<name> on pmOS/Alpine.
try:
    _tz = "UTC"
    if os.path.islink("/etc/localtime"):
        _tz = os.readlink("/etc/localtime").split("zoneinfo/")[-1]
    elif os.path.isfile("/etc/timezone"):
        _tz = (rd("/etc/timezone") or _tz).strip()
    out["timezone"] = _tz
except Exception:
    out["timezone"] = None
try:
    out["tz_offset"] = time.strftime("%z")  # +0800
except Exception:
    out["tz_offset"] = None
remoteprocs = []
for d in sorted(glob.glob("/sys/class/remoteproc/remoteproc*")):
    remoteprocs.append({"name": rd(d+"/name"), "state": rd(d+"/state")})
out["remoteprocs"] = remoteprocs
out["drm"] = [os.path.basename(x) for x in glob.glob("/sys/class/drm/card*") if os.path.isdir(x)]

# ---- battery ----
# 2026-11-30: this device (Xiaomi Mi 6 / sagit, pmOS 6.0.0) has NO battery node at all.
# It is not a frontend read failure - the kernel never created it. dmesg shows
#   qcom-fg ... Could not read CHG base address from dt  -> fuel-gauge probe -22,
# and the devicetree sets charger@1000 to status=disabled.
# So report the three things separately; "no driver" is NOT "read failed":
#   battery_percent/available - only when power_supply exists (always None/False here)
#   battery_status            - raw charging state (Charging/Discharging/Full), if any
#   usb_udc_state/connected   - the only "cable present" signal when no power driver
caps = []
for b in glob.glob("/sys/class/power_supply/*/capacity"):
    v = num(b, -1)
    if 0 <= v <= 100: caps.append(v)
out["battery_percent"] = round(caps[0]) if caps else None
out["battery_available"] = bool(caps)

# Charging state: prefer power_supply status (takes effect by itself once the
# kernel driver is fixed - the frontend needs no change).
_stats = []
for b in glob.glob("/sys/class/power_supply/*/status"):
    v = rd(b, "") or ""
    if v.strip(): _stats.append(v.strip())
out["battery_status"] = _stats[0] if _stats else None

# USB cable present: the UDC state. `not attached` = no cable.
# Anything else (attached/powered/default/addressed/configured) = a host supplied
# VBUS and finished enumeration. WARNING: this only proves "cable in, host feeding
# power", NOT "charging": a dumb charger (power only, no data) is missed, and a
# full battery is not reported either. So the frontend must label it USB, not charging.
_udc = glob.glob("/sys/class/udc/*/state")
_ustate = (rd(_udc[0], "") or "").strip() if _udc else ""
out["usb_udc_state"] = _ustate or None
out["usb_connected"] = bool(_ustate) and _ustate != "not attached"

# ---- services ----
svc = {}
rs = run(["rc-status"], 4)
for name in ("qq-bridge","qq-doupo-agent","logview","wifi-watchdogd","networkmanager","sshd","nftables","crond","syslog","busybox-cron"):
    for ln in rs.splitlines():
        if name in ln:
            svc[name] = "started" if "started" in ln else ("stopped" if "stopped" in ln else "unknown")
            break
out["services"] = svc

# ---- wifi health (dmesg counters since boot) ----
dm = run(["dmesg"], 4)
out["dmesg"] = {
    "amsdu": dm.count("failed to extract amsdu"),
    "recovered": dm.count("device successfully recovered"),
    "crashed": dm.count("firmware crashed"),
    "vdev_hang": dm.count("failed to create WMI vdev"),
    "msa_rejected": dm.count("msa info req rejected"),
}

# When battery/charging cannot be read, also return the REAL kernel reason -
# otherwise the user only sees a dash and cannot tell "driver missing" from
# "frontend broken". The frontend tooltip quotes this code, so the wording is
# not hardcoded in the frontend.
_chg_disabled = False
for dt in glob.glob("/sys/firmware/devicetree/base/soc/spmi@*/pmic@*/charger@*/status"):
    if "disabled" in (rd(dt, "") or ""):
        _chg_disabled = True
out["charger_dt_disabled"] = _chg_disabled
if out["battery_available"]:
    out["battery_reason"] = None
elif "Couldn't read CHG base address" in dm:
    out["battery_reason"] = "fuelgauge_probe_failed"
elif _chg_disabled:
    out["battery_reason"] = "charger_disabled_in_dt"
else:
    out["battery_reason"] = "no_power_supply_node"

# ---- bot ----
pid = rd("/run/qq-bridge.pid")
out["bot_pid"] = int(pid) if (pid and pid.isdigit()) else None

# Bot identity from production .env (non-secret keys only). The UI must not
# hardcode the QQ number: OFFICIAL_APPID is the account actually serving the
# group; BOT_UIN is the (unused on phone) NapCat main account. PORT is the
# OneBot HTTP endpoint the console shows. Never read KEY/SECRET/TOKEN here.
def env_val(key):
    for line in (rd("/home/pmos/qq_bridge/.env", "") or "").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            return v.strip().strip('"').strip("'")
    return None

official_appid = env_val("OFFICIAL_APPID")
out["bot_identity"] = {
    "official_appid": official_appid,
    "bot_uin": env_val("BOT_UIN"),
    "port": env_val("PORT"),
    "official_enable": (env_val("OFFICIAL_ENABLE") or "").lower() in ("1", "true", "yes", "on"),
    # The account really serving groups is the official app id; fall back to
    # BOT_UIN only when official channel is disabled.
    "active_uin": official_appid if (env_val("OFFICIAL_ENABLE") or "").lower() in ("1", "true", "yes", "on") else env_val("BOT_UIN"),
}

# Real OneBot V11 protocol endpoint settings from the production .env.
# The config page must render the phone's ACTUAL endpoint, not a placeholder.
# The access token is a secret: return only a mask + presence flag, never the
# full value to the browser or into the history sqlite (LOG-04).
def mask_token(t):
    if not t:
        return ""
    if len(t) <= 8:
        return t[:2] + "****"
    return t[:4] + "****" + t[-4:]

_token = env_val("ONEBOT_V11_ACCESS_TOKEN") or ""
_port_raw = env_val("PORT") or "8081"
try:
    _port = int(_port_raw)
except Exception:
    _port = 8081
out["onebot_config"] = {
    "host": env_val("HOST") or "0.0.0.0",
    "port": _port,
    "driver": env_val("DRIVER") or "~fastapi",
    "token_configured": bool(_token),
    "token_masked": mask_token(_token),
    "official_enable": (env_val("OFFICIAL_ENABLE") or "").lower() in ("1", "true", "yes", "on"),
    "official_appid": env_val("OFFICIAL_APPID"),
    "official_use_websocket": (env_val("OFFICIAL_USE_WEBSOCKET") or "").lower() in ("1", "true", "yes", "on"),
}

# Bot process uptime from /proc/<pid>/stat starttime (clock ticks) vs /proc/uptime.
# Without this the console shows "process 0 seconds" even when bot has run for hours.
if out["bot_pid"]:
    try:
        st = rd("/proc/%d/stat" % out["bot_pid"], "").split()
        btime = int(st[21]) / os.sysconf("SC_CLK_TCK")
        up = float((rd("/proc/uptime", "0 0").split() or ["0"])[0])
        out["bot_uptime_s"] = max(0, int(up - btime))
    except Exception:
        out["bot_uptime_s"] = 0
else:
    out["bot_uptime_s"] = 0

# Explicit success flag. map_system sets systemInfo.ready = bool(d.get("ok"));
# without this key -> ready=False -> UI says "device offline" even when data is real.
out["ok"] = True

print(json.dumps(out, ensure_ascii=False))
'''


def _ssh_collect() -> dict:
    # 经 stdin 把脚本喂给远端 `python3 -`，彻底避开 Windows subprocess 对长命令行的
    # 引号转义问题（旧做法 python3 -c "base64..." 在脚本变长后触发 ash unterminated quote）。
    cmd = [
        "ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8",
        "-o", "BatchMode=yes", HOST, "python3 -",
    ]
    # 显式 UTF-8：远端是 musl/Alpine，stdin 里任何非 ASCII 字节都必须按 UTF-8 解码，
    # 否则 python3 报 "Non-UTF-8 code ... no encoding declared" 整包采集失败（2026-11-22 实证）。
    # 同时脚本体本身保持纯 ASCII（注释也用英文），双保险。
    p = subprocess.run(cmd, input=_COLLECT_PY, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=SSH_TIMEOUT)
    if p.returncode != 0:
        raise RuntimeError("ssh rc=%d: %s" % (p.returncode, (p.stderr or "").strip()[:300]))
    line = (p.stdout or "").strip().splitlines()[-1]
    data = json.loads(line)
    if not isinstance(data, dict):
        raise RuntimeError("bad payload")
    return data


_cache = {"t": 0.0, "data": None}


def _init_db():
    try:
        Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(_DB_PATH, timeout=5)
        con.execute("""CREATE TABLE IF NOT EXISTS snapshots (
            ts INTEGER PRIMARY KEY, cpu REAL, mem REAL, temp REAL,
            load1 REAL, wifi_ok INTEGER, bot_ok INTEGER, anomalies TEXT)""")
        con.commit(); con.close()
    except Exception:
        pass


def _store_snapshot(data: dict):
    """把关键指标落历史（只本机），失败不影响采集。"""
    try:
        anomalies = [k for k, v in (data.get("dmesg") or {}).items() if v and v > 0]
        con = sqlite3.connect(_DB_PATH, timeout=5)
        con.execute(
            "INSERT OR REPLACE INTO snapshots(ts,cpu,mem,temp,load1,wifi_ok,bot_ok,anomalies) VALUES(?,?,?,?,?,?,?,?)",
            (data.get("ts"), data.get("cpu_percent"), data.get("mem_percent"),
             data.get("temp_c"), data.get("load1"),
             1 if data.get("wlan0", {}).get("up") else 0,
             1 if data.get("bot_pid") else 0,
             json.dumps(anomalies, ensure_ascii=False)),
        )
        con.commit(); con.close()
    except Exception:
        pass


def history(limit: int = 60) -> dict:
    """返回最近的采集快照（供趋势图）。"""
    try:
        con = sqlite3.connect(_DB_PATH, timeout=5)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT ts,cpu,mem,temp,load1,wifi_ok,bot_ok,anomalies FROM snapshots ORDER BY ts DESC LIMIT ?",
            (max(1, min(500, limit)),),
        ).fetchall()
        con.close()
        return {"ok": True, "rows": [dict(r) for r in reversed(rows)]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300], "rows": []}


def collect_phone_status(force: bool = False) -> dict:
    """返回手机状态字典。带 3s 缓存，失败返回 {ok:false,error}。"""
    now = time.time()
    if not force and _cache["data"] is not None and now - _cache["t"] < _CACHE_TTL:
        d = dict(_cache["data"]); d["cached"] = True
        return d
    try:
        data = _ssh_collect()
        data["ok"] = True
        data["error"] = None
        data["cached"] = False
        data["ts"] = int(now)
        _cache["data"] = data
        _cache["t"] = now
        _init_db()
        _store_snapshot(data)
        return data
    except Exception as e:
        return {"ok": False, "error": str(e)[:400], "cached": False, "ts": int(now)}


if __name__ == "__main__":
    print(json.dumps(collect_phone_status(force=True), ensure_ascii=False, indent=2))
