# -*- coding: utf-8 -*-
"""phone_status 采集模块的契约测试。

守的行为（用户感受得到）：
  1. 采集成功时，页面需要的每个字段都在、且类型正确（数值/字典），
     否则前端环形指标会显示 '—' 或崩（曾真实发生 disk_used_mb 字段名写错）。
  2. SSH 失败时返回 {ok:false,error}，绝不抛异常把 8099 打挂，也不造假数据。
  3. 电池节点缺失时 battery_available=false，不编造电量数字。
  4. 3 秒缓存生效，避免前端轮询把 SSH 打爆。
"""
import json
import os
import re
from unittest.mock import patch

import pytest

from server import phone_status as ps


def _sample_payload():
    """一段与真手机输出同构的采集结果（数值为典型值）。"""
    return {
        "cpu_percent": 0.5, "cpu_cores": 8, "load1": 0.0, "load5": 0.01,
        "mem_total_mb": 5651, "mem_avail_mb": 5122, "mem_used_mb": 529,
        "mem_percent": 9.4, "temp_c": 29.8,
        "battery_percent": None, "battery_available": False,
        "uptime_s": 1672, "wifi_ip": "192.168.0.50", "wifi_up": True,
        "wifi_link": "UP", "disk_total_gb": 4.61, "disk_used_gb": 1.31,
        "disk_percent": 30,
        "services": {"qq-bridge": "started", "sshd": "started"},
        "dmesg": {"amsdu": 0, "recovered": 0, "crashed": 0, "vdev_hang": 0, "msa_rejected": 0},
        "bot_pid": 2139,
    }


class _Proc:
    def __init__(self, rc, out, err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_collect_success_fields_contract():
    """成功采集：前端依赖的字段必须齐全且类型正确。"""
    payload = _sample_payload()
    with patch.object(ps, "_ssh_collect", return_value=payload):
        data = ps.collect_phone_status(force=True)
    assert data["ok"] is True
    for k in ("cpu_percent", "mem_percent", "temp_c", "load1", "disk_used_gb", "disk_total_gb", "disk_percent", "uptime_s", "bot_pid"):
        assert k in data, f"missing field {k}"
    # 数值字段必须能参与前端运算（不是 None / 字符串）
    for k in ("cpu_percent", "mem_percent", "temp_c", "disk_used_gb", "disk_total_gb"):
        assert isinstance(data[k], (int, float)), f"{k} not numeric: {data[k]!r}"
    assert isinstance(data["services"], dict)
    assert set(data["dmesg"]) == {"amsdu", "recovered", "crashed", "vdev_hang", "msa_rejected"}


def test_battery_missing_is_explicit_not_fabricated():
    """电池节点缺失：明确标记不可用，且不编造电量。"""
    payload = _sample_payload()
    with patch.object(ps, "_ssh_collect", return_value=payload):
        data = ps.collect_phone_status(force=True)
    assert data["battery_available"] is False
    assert data["battery_percent"] is None


def test_ssh_failure_returns_structured_error():
    """SSH 失败：返回结构化错误，不抛异常、不造假数据。"""
    with patch.object(ps, "_ssh_collect", side_effect=RuntimeError("ssh rc=255: timeout")):
        data = ps.collect_phone_status(force=True)
    assert data["ok"] is False
    assert "ssh rc=255" in data["error"]
    assert "cpu_percent" not in data  # 不造假：失败时不返回伪指标


def test_cache_avoids_repeated_ssh():
    """3 秒内二次调用走缓存，不重复打 SSH。"""
    calls = {"n": 0}
    def fake():
        calls["n"] += 1
        return _sample_payload()
    ps._cache["data"] = None
    ps._cache["t"] = 0
    with patch.object(ps, "_ssh_collect", side_effect=fake):
        ps.collect_phone_status(force=True)   # 真采集
        d2 = ps.collect_phone_status(force=False)  # 走缓存
    assert calls["n"] == 1, f"ssh called {calls['n']} times"
    assert d2.get("cached") is True


def test_ssh_collect_parses_last_json_line():
    """SSH 输出尾部有噪声时，仍取最后一行 JSON 正确解析。"""
    out = "warning noise\n" + json.dumps(_sample_payload(), ensure_ascii=False)
    with patch.object(ps.subprocess, "run", return_value=_Proc(0, out, "")):
        data = ps._ssh_collect()
    assert data["wifi_ip"] == "192.168.0.50"
    assert data["bot_pid"] == 2139


# --- 2026-11-22 页面全 0 的三个真 bug 的守门（mock 测不到，必须查源码/真链路）---

def _remote_script_body() -> str:
    src = open(ps.__file__, encoding="utf-8").read()
    a = src.index("_COLLECT_PY = r'''") + len("_COLLECT_PY = r'''")
    b = src.index("'''", a)
    return src[a:b]


def test_remote_script_is_ascii_only():
    """喂给手机 python3 - 的脚本体必须纯 ASCII。

    2026-11-22：脚本里一个中文注释 `# 每核当前频率` 经 ssh stdin 传过去后
    字节被破坏，远端报 Non-UTF-8 code / no encoding declared → SyntaxError
    → 整包采集失败 → 页面 CPU/内存全 0。注释也必须用英文。
    """
    body = _remote_script_body()
    bad = [(i, ln) for i, ln in enumerate(body.splitlines(), 1)
           if any(ord(c) > 127 for c in ln)]
    assert not bad, f"远端脚本含非 ASCII 行（ssh stdin 会破坏）：{bad[:3]}"


def test_remote_script_explicit_utf8_encoding():
    """subprocess 必须显式 encoding=utf-8，不能依赖 Windows 本地默认编码。"""
    import inspect
    src = inspect.getsource(ps._ssh_collect)
    assert "encoding=\"utf-8\"" in src or "encoding='utf-8'" in src, \
        "_ssh_collect 必须显式 encoding=utf-8（否则远端 musl python3 解码 stdin 出错）"


def test_remote_script_sets_ok_flag():
    """远端脚本体必须显式输出 ok=True。

    map_system 的 systemInfo.ready = bool(d.get("ok"))；缺这个键 → ready=False
    → 前端判定「未连接设备」，即使 CPU/内存数据都是真的。
    """
    import re
    body = _remote_script_body()
    # 正则钉「行首（可含缩进）+ out["ok"] = True」，注释掉不算数
    # （2026-11-22 变异白守实证：纯子串断言会被 `# out["ok"] = True` 骗过）
    assert re.search(r'^\s*out\["ok"\]\s*=\s*True\s*$', body, re.M), \
        "远端脚本缺有效的 out[\"ok\"] = True 赋值 —— 页面 systemInfo.ready 会永远 False"


def test_uptime_reads_first_field_only():
    """/proc/uptime 是 "up idle" 两列，只能取第一列。整串 float() 会抛异常得 0。"""
    body = _remote_script_body()
    line = next(l for l in body.splitlines() if 'out["uptime_s"]' in l)
    assert '/proc/uptime' in line and '.split()' in line and '[0]' in line, \
        f"uptime_s 必须用 split() 取第一字段，当前：{line!r}"


def test_remote_script_exposes_timezone_fields():
    """顶部硬件条要显示手机本地时间+时区；采集脚本必须输出 timezone/tz_offset。

    2026-11-22：手机 /etc/localtime 软链 -> Asia/Shanghai，脚本读它得规范时区名。
    缺字段会让顶部条显示「—」，用户看不到时区（用户诉求「查漏补缺」）。
    """
    body = _remote_script_body()
    assert 'out["timezone"]' in body, "采集脚本缺 timezone 字段 —— 顶部条时区会显示 —"
    assert 'out["tz_offset"]' in body, "采集脚本缺 tz_offset 字段 —— UTC 偏移丢失"
    # 反硬编码：时区必须来自 /etc/localtime 软链解析，不许写死任何具体时区名。
    # 变异反证：把 os.readlink(...).split(...) 换成 "Asia/Shanghai" 必须报红。
    assert "os.readlink" in body and '"/etc/localtime"' in body, \
        "timezone 必须从 /etc/localtime 软链动态解析，不能写死"
    tz_assign = [l for l in body.splitlines() if 'out["timezone"]' in l and "=" in l]
    assert tz_assign and all("Asia/Shanghai" not in l and "UTC+08" not in l for l in tz_assign), \
        "时区赋值行不得写死具体值：%r" % tz_assign


def test_map_system_ready_follows_ok():
    """映射层：ok 缺失/False → ready=False；ok=True → ready=True（页面连接态唯一来源）。"""
    from server.phone_console import map_system
    good = map_system(_sample_payload() | {"ok": True})
    assert good["systemInfo"]["ready"] is True
    no_ok = dict(_sample_payload())
    no_ok.pop("ok", None)
    assert map_system(no_ok)["systemInfo"]["ready"] is False
    assert map_system(_sample_payload() | {"ok": False})["systemInfo"]["ready"] is False


# --- 2026-11-30 电量读不到 → 退到「充电状态 / 插没插线」 ---
#
# 用户诉求原话：「电量获取不到的话，看看能不能获取到充电状态，是否充电中」。
# 上机实证（小米6/sagit，pmOS 6.0.0）：/sys/class/power_supply 是**空目录**，
#   dmesg: qcom-fg ... Could not read CHG base address from dt -> probe -22，
#   设备树 charger@1000 / status = disabled，qcom_pmi8998_charger.ko 存在但未加载。
# 所以「charging 状态」同样拿不到（Charging 正是该驱动上报的），唯一还有的电信号是
# /sys/class/udc/a800000.usb/state = configured。下面三个用例钉住这条链路的三个点。

# 抽成模块常量，变异反证时可临时指到改坏的副本（见 tools/probe_phone_status_charging_20261130.py）
_VUE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "src", "components", "QQOfficialConsole.vue",
)

def test_remote_script_exposes_charging_fallback_fields():
    """采集脚本必须能回答「在不在充电 / 插没插线」，否则电量拿不到时页面只剩一个「—」。"""
    body = _remote_script_body()
    for k in ("battery_status", "usb_udc_state", "usb_connected",
              "charger_dt_disabled", "battery_reason"):
        assert 'out["%s"]' % k in body, \
            "采集脚本缺 %s 字段 —— 电量拿不到时无法退到充电/USB 状态" % k
    # usb_connected 的唯一否定判据必须是 UDC 的 "not attached"，不许拿 operstate 之类猜。
    line = next(l for l in body.splitlines() if 'out["usb_connected"]' in l and "=" in l)
    assert "not attached" in line, "usb_connected 必须以 UDC 的 'not attached' 为界：%r" % line
    # 三个原因码都要在；前端 tooltip 直接引用它们，缺一个就退化成「电池节点未暴露」。
    for code in ("fuelgauge_probe_failed", "charger_disabled_in_dt", "no_power_supply_node"):
        assert '"%s"' % code in body, "缺原因码 %s" % code


def test_battery_reason_prefers_fuel_gauge_over_disabled_dt():
    """两个原因同时成立时，必须先报「燃料计 probe 失败」。

    本机实证：dmesg 有 probe -22，同时 charger@1000 也是 disabled，两者都为真。
    真正让 /sys/class/power_supply 空掉的是前者；判定顺序写反就会把根因说错，
    用户按 tooltip 去修设备树会白忙一场。
    """
    body = _remote_script_body()
    i_fg = body.index('"fuelgauge_probe_failed"')
    i_dt = body.index('"charger_disabled_in_dt"')
    i_none = body.index('"no_power_supply_node"')
    assert i_fg < i_dt < i_none, \
        "battery_reason 判定顺序必须是 燃料计probe失败 → 设备树disabled → 兜底"


def test_frontend_never_labels_usb_as_charging():
    """USB 线在位 ≠ 正在充电，前端标签必须随数据源切换。

    UDC=configured 只证明「线在位 + 主机给了 VBUS 并完成枚举」：只给电不给数据的
    充电头会漏报、充满后也不报。若前端统一写「充电中」，就是在给用户一个假结论。
    """
    src = open(_VUE_FILE, encoding="utf-8").read()
    line = next(l for l in src.splitlines() if "const chargeLabel" in l)
    assert "'充'" in line and "'USB'" in line, \
        "chargeLabel 必须按 battery_status 是否存在分流为「充 / USB」：%r" % line
    assert "充电" not in line, "没有 power_supply 时不得使用「充电」字样：%r" % line
    assert "usb_connected ? '已连' : '未连'" in src, \
        "USB 分支必须用 usb_connected 给出「已连/未连」，不能写死"
    # tooltip 必须自己说清「读不到是否真的在充电」，别让用户以为绿点=在充电
    assert "读不到" in src and "漏报" in src, \
        "USB 分支的 tooltip 必须声明它不等于充电中（漏报/不报）"
