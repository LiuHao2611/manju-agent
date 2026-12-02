# -*- coding: utf-8 -*-
"""WiFi 管理守门（2026-11-30）。

手机 WiFi 断开时 192.168.0.50 不可达，救急链路是 USB RNDIS 172.16.42.1。
这里全部 mock SSH，不连真机，锁住四条不能回退的行为：

  1. 链路解析：auto / wifi / usb 三条固定地址，任意 host 一律不接；
     auto 先探 WiFi，不通才退 USB（探测失败也必须能走 USB）。
  2. WiFi 状态解析：nmcli -t 输出按列切成 devices/connections/networks，
     信号倒序；USB 链路采集与 WiFi 走同一套解析。
  3. 连接白名单：非法字符（含 shell 元字符 / 换行）不发 ssh；
     未保存的网络不带密码时拒绝；带密码走 dev wifi connect。
  4. 凭据 hygiene：密码不进审计 detail、不进返回体；链接名 shlex 转义。

用 pytest 的 monkeypatch 替换 phone_ops._ssh / _probe_wifi_link / _audit。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server import phone_ops as po  # noqa: E402


class FakeP:
    def __init__(self, out="", err="", rc=0):
        self.stdout, self.stderr, self.returncode = out, err, rc


# ---------------------------------------------------------------- 链路解析
def test_link_host_only_accepts_fixed_addresses():
    assert po._wifi_link_host("usb")[0] == po.HOST_USB
    assert po._wifi_link_host("rndis")[0] == po.HOST_USB
    assert po._wifi_link_host("wifi")[0] == po.HOST_WIFI
    assert po._wifi_link_host("wlan")[0] == po.HOST_WIFI
    # auto / 未知 / 空 → None，交给探测；绝不把用户输入当 host
    for v in ("auto", "", None, "192.168.0.50", "evil.com", "pmos@1.2.3.4"):
        assert po._wifi_link_host(v)[0] is None, "任意 host 不能被接受: %r" % v


def test_resolve_host_auto_falls_back_to_usb(monkeypatch):
    monkeypatch.setattr(po, "_probe_wifi_link", lambda: False)
    host, used, reach = po._resolve_host("auto")
    assert (host, used, reach) == (po.HOST_USB, "usb", False)


def test_resolve_host_auto_prefers_wifi(monkeypatch):
    monkeypatch.setattr(po, "_probe_wifi_link", lambda: True)
    host, used, reach = po._resolve_host("auto")
    assert (host, used, reach) == (po.HOST_WIFI, "wifi", True)


def test_resolve_host_explicit_link_skips_probe(monkeypatch):
    def must_not_probe():
        raise AssertionError("显式链路不该触发 WiFi 探测")
    monkeypatch.setattr(po, "_probe_wifi_link", must_not_probe)
    assert po._resolve_host("usb")[1] == "usb"
    assert po._resolve_host("wifi")[1] == "wifi"


# ---------------------------------------------------------------- 状态解析
def test_wifi_status_parses_nmcli_columns(monkeypatch):
    def fake_nmcli(args, host, timeout=14):
        joined = " ".join(args)
        if "dev status" in joined:
            return FakeP("wlan0:wifi:connected:FourSeasons_Plus_XA\nusb0:ethernet:connected:USB Networking\n")
        if "con show" in joined:
            return FakeP("FourSeasons_Plus_XA:802-11-wireless:yes\nlo:loopback:no\n")
        return FakeP("")
    nets = [{"in_use": True, "ssid": "FourSeasons_Plus_XA", "signal": 72, "security": "WPA1 WPA2"},
            {"in_use": False, "ssid": "Guest", "signal": 31, "security": "WPA2"}]
    monkeypatch.setattr(po, "_nmcli", fake_nmcli)
    monkeypatch.setattr(po, "_scan_wifi_networks", lambda *a, **k: (nets, 1234.0, False))
    monkeypatch.setattr(po, "_audit", lambda *a: None)

    r = po.wifi_status("wifi", scan=True)
    assert r["ok"] and r["link"] == "wifi"
    assert r["devices"][0] == {"device": "wlan0", "type": "wifi",
                               "state": "connected", "connection": "FourSeasons_Plus_XA"}
    assert r["connections"][1]["autoconnect"] is False
    assert [n["ssid"] for n in r["networks"]] == ["FourSeasons_Plus_XA", "Guest"]  # 信号倒序
    assert r["networks"][0]["signal"] == 72 and r["networks"][0]["in_use"] is True
    assert r["scanned_at"] == 1234.0 and r["scan_from_cache"] is False


def test_wifi_status_usb_link_uses_usb_host(monkeypatch):
    seen = {}
    def fake_nmcli(args, host, timeout=14):
        seen["host"] = host
        return FakeP("wlan0:wifi:disconnected:\n")
    monkeypatch.setattr(po, "_nmcli", fake_nmcli)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.wifi_status("usb", scan=False)
    assert r["link"] == "usb" and seen["host"] == po.HOST_USB
    assert r["devices"][0]["state"] == "disconnected"


# ---------------------------------------------------------------- 连接白名单
@pytest.mark.parametrize("name", [
    "reboot; rm -rf /", "bad|name", "a\nb", "$(whoami)", "a`id`", "a&&b", "", "x" * 65,
])
def test_illegal_name_rejected_without_ssh(monkeypatch, name):
    def must_not_ssh(*a, **k):
        raise AssertionError("非法名字不该发 ssh")
    monkeypatch.setattr(po, "_ssh", must_not_ssh)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.wifi_connect(name, link="usb")
    assert r["ok"] is False and r["error"]


def test_unsaved_name_without_password_rejected(monkeypatch):
    monkeypatch.setattr(po, "_saved_connections", lambda *a, **k: ["FourSeasons_Plus_XA"])
    def must_not_ssh(*a, **k):
        raise AssertionError("未保存网络不该发 ssh")
    monkeypatch.setattr(po, "_ssh", must_not_ssh)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.wifi_connect("Roaming_Guest", link="usb")
    assert r["ok"] is False and "不是已保存" in r["error"]


def test_saved_name_connects_via_sudo_with_quoted_name(monkeypatch):
    seen = {}
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        seen["cmd"], seen["host"], seen["stdin"] = args[0], host, stdin
        return FakeP("Connection successfully activated\n")
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_saved_connections", lambda *a, **k: ["FourSeasons_Plus_XA"])
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw123456")
    r = po.wifi_connect("FourSeasons_Plus_XA", link="usb")
    assert r["ok"] is True and r["rc"] == 0
    assert "sudo -S -p ''" in seen["cmd"]
    assert "nmcli connection up FourSeasons_Plus_XA" in seen["cmd"]
    assert seen["stdin"].startswith("pw123456\n")
    assert "pw123456" not in seen["cmd"]  # sudo 口令不进 argv
    assert seen["host"] == po.HOST_USB


# ---------------------------------------------------------------- 凭据 hygiene
def test_password_never_in_argv_audit_or_response(monkeypatch):
    audits, seen = [], {}
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        seen["cmd"], seen["stdin"] = args[0], stdin
        return FakeP("connected\n")
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_audit", lambda action, detail, ok: audits.append((action, detail, ok)))
    sudo_secret = "ZXCV-9988-root"  # 不与变量名 __sudopw / __wpwd 撞
    monkeypatch.setattr(po, "_sudo_pw", lambda: sudo_secret)
    secret = "sup3r-s3cret-pw"
    r = po.wifi_connect("New_Net", link="usb", password=secret)
    # 返回体与审计都不含明文口令
    assert secret not in str(r)
    assert all(secret not in (detail or "") for _, detail, _ in audits)
    # stdin 两行：第一行 sudo 口令、第二行 WiFi 口令；都不进 ssh 命令行
    assert seen["stdin"] == sudo_secret + "\n" + secret + "\n"
    assert secret not in seen["cmd"] and sudo_secret not in seen["cmd"]
    assert "sudo -S -p ''" in seen["cmd"]
    assert 'read -r __wpwd' in seen["cmd"] and 'password "$__wpwd"' in seen["cmd"]


def test_connect_commands_always_use_sudo(monkeypatch):
    """nmcli 改网络必须 root；两条连接路径都带 sudo -S，防有人图省事去掉后又坏。"""
    import inspect
    src = inspect.getsource(po.wifi_connect)
    assert src.count("sudo -S -p ''") >= 2, "两条连接路径（已保存/新网络）都必须走 sudo -S"


def test_name_with_space_gets_shell_quoted(monkeypatch):
    seen = {}
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        seen["cmd"] = args[0]
        return FakeP("ok\n")
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_saved_connections", lambda *a, **k: ["My WiFi 5G"])
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    r = po.wifi_connect("My WiFi 5G", link="wifi")
    assert r["ok"] is True
    assert seen["cmd"].endswith("nmcli connection up 'My WiFi 5G'")


# ---------------------------------------------------------------- 主动扫描 + 限频缓存
def test_scan_uses_sudo_rescan_and_filters_empty_ssid(monkeypatch):
    """必须 sudo --rescan yes 才能扫到周围全部 AP；空 SSID/重名项要过滤去重。"""
    seen = {}
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        seen["cmd"], seen["stdin"] = args[0], stdin
        return FakeP("*:FourSeasons_Plus_XA:95:WPA1 WPA2\n"
                     ":Guest:80:WPA2\n"
                     "::60:WPA2\n"          # 空 SSID，隐藏网络，应丢弃
                     ":Guest:30:WPA2\n"     # 重名，保留信号强的
                     ":Hotel-5G:50:WPA2 WPA3\n")
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_sudo_pw", lambda: "rootpw")
    monkeypatch.setattr(po, "_wifi_scan_cache", {"ts": 0.0, "networks": [], "host": ""})

    nets, _, from_cache = po._scan_wifi_networks(po.HOST_WIFI, force=True)
    assert from_cache is False
    assert [n["ssid"] for n in nets] == ["FourSeasons_Plus_XA", "Guest", "Hotel-5G"]
    assert [n["signal"] for n in nets] == [95, 80, 50]  # 信号倒序、重名取强的
    assert "sudo -S -p ''" in seen["cmd"] and "--rescan yes" in seen["cmd"]
    assert seen["stdin"].startswith("rootpw\n") and "rootpw" not in seen["cmd"]


def test_scan_cache_avoids_rescan_within_ttl(monkeypatch):
    """15s 轮询不能每次都 rescan（射频高负荷），TTL 内应走缓存。"""
    calls = []
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        calls.append(args[0])
        return FakeP("*:A:70:WPA2\n")
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    cache = {"ts": 0.0, "networks": [], "host": ""}
    monkeypatch.setattr(po, "_wifi_scan_cache", cache)

    po._scan_wifi_networks(po.HOST_WIFI, force=True)   # 强制扫一次
    assert len(calls) == 1
    nets, _, from_cache = po._scan_wifi_networks(po.HOST_WIFI, force=False)
    assert from_cache is True and len(calls) == 1      # TTL 内不重扫
    assert nets and nets[0]["ssid"] == "A"
    po._scan_wifi_networks(po.HOST_WIFI, force=True)    # 强制再扫
    assert len(calls) == 2


def test_scan_cache_is_per_host(monkeypatch):
    """切到 USB 链路时不能复用 WiFi 链路的扫描缓存（host 不同）。"""
    calls = []
    monkeypatch.setattr(po, "_ssh", lambda args, **k: (calls.append(k.get("host")) or FakeP("*:A:70:WPA2\n")))
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    monkeypatch.setattr(po, "_wifi_scan_cache", {"ts": 0.0, "networks": [], "host": ""})

    po._scan_wifi_networks(po.HOST_WIFI, force=True)
    po._scan_wifi_networks(po.HOST_USB, force=False)  # host 变了，缓存不匹配 → 重扫
    assert calls == [po.HOST_WIFI, po.HOST_USB]


def test_status_passes_force_scan_flag(monkeypatch):
    """端点 force_scan 必须透传到扫描函数。"""
    seen = {}
    def fake_scan(host, force=False):
        seen["force"] = force
        return ([{"in_use": False, "ssid": "A", "signal": 70, "security": "WPA2"}], 1.0, False)
    monkeypatch.setattr(po, "_nmcli", lambda *a, **k: FakeP("wlan0:wifi:connected:A\n" if "dev status" in " ".join(a[0]) else ""))
    monkeypatch.setattr(po, "_scan_wifi_networks", fake_scan)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.wifi_status("wifi", scan=True, force_scan=True)
    assert seen["force"] is True and r["scan_from_cache"] is False
