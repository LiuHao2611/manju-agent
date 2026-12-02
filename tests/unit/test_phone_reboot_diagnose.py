# -*- coding: utf-8 -*-
"""重启手机 + 连接自检守门（2026-12-01）。

全部 mock，不连真机。锁住不能回退的行为：
  1. 重启必须 armed=True（后端二次确认闸），未确认绝不发 ssh；
  2. 重启命令写死 shutdown -r、走 USB 链路、sudo 口令走 stdin 不进 argv；
  3. reboot 超时/rc!=0 按「命令已送达」处理（重启会主动断 SSH）；
  4. 诊断不泄露 sudo 口令 / 私钥内容；TCP 探测纯判可达。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server import phone_ops as po  # noqa: E402


class FakeP:
    def __init__(self, out="", err="", rc=0):
        self.stdout, self.stderr, self.returncode = out, err, rc


# ---------------------------------------------------------------- 重启二次确认闸
def test_reboot_requires_armed(monkeypatch):
    def must_not_ssh(*a, **k):
        raise AssertionError("未确认时绝不能发 ssh")
    monkeypatch.setattr(po, "_ssh", must_not_ssh)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.reboot_phone(armed=False)
    assert r["ok"] is False and r["blocked"] is True
    # 只有精确 True 才算（字符串 "true" / 1 都不行，防前端误传）
    for bad in ("true", 1, "yes", None):
        r = po.reboot_phone(armed=bad)
        assert r["ok"] is False, "armed=%r 不该通过" % bad


def test_reboot_command_fixed_usb_and_sudo_stdin(monkeypatch):
    seen = {}
    def fake_ssh(args, stdin=None, timeout=None, host=None):
        seen.update(cmd=args[0], stdin=stdin, host=host)
        return FakeP("", rc=0)
    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    secret = "ROOTPW-7788"
    monkeypatch.setattr(po, "_sudo_pw", lambda: secret)

    r = po.reboot_phone(armed=True, delay=1)
    assert r["ok"] is True and r["sent"] is True
    assert seen["host"] == po.HOST_USB, "重启必须走 USB，不能走会断的 WiFi"
    assert "shutdown -r" in seen["cmd"], "命令写死 shutdown -r，不接受用户输入"
    assert "sudo -S -p ''" in seen["cmd"]
    assert secret not in seen["cmd"], "sudo 口令绝不进 argv"
    assert seen["stdin"] == secret + "\n"


def test_reboot_does_not_take_user_command(monkeypatch):
    """reboot_phone 不接收任何命令参数 —— 从源码签名锁死，防有人加 cmd 参数。"""
    import inspect
    params = inspect.signature(po.reboot_phone).parameters
    assert set(params) == {"armed", "delay"}, "重启函数参数只能是 armed/delay，不允许传任意命令"


def test_reboot_timeout_treated_as_sent(monkeypatch):
    """重启切断 SSH 导致超时 —— 这是命令送达的证据，不能判失败。"""
    def timeout_ssh(*a, **k):
        import subprocess
        raise subprocess.TimeoutExpired(cmd="ssh", timeout=20)
    monkeypatch.setattr(po, "_ssh", timeout_ssh)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.reboot_phone(armed=True)
    assert r["ok"] is True and r["sent"] is True


def test_reboot_auth_failure_is_not_sent(monkeypatch):
    """只有明确的认证失败/命令不存在证据才判未送达。"""
    monkeypatch.setattr(po, "_ssh", lambda *a, **k: FakeP("", "sudo: incorrect password", rc=1))
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.reboot_phone(armed=True)
    assert r["ok"] is False and r["sent"] is False


def test_reboot_delay_clamped(monkeypatch):
    seen = {}
    monkeypatch.setattr(po, "_ssh", lambda a, **k: (seen.update(cmd=a[0]) or FakeP()))
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    po.reboot_phone(armed=True, delay=9999)
    assert "shutdown -r +60" in seen["cmd"], "delay 上限 60s"


# ---------------------------------------------------------------- 连接自检 hygiene
def test_diagnose_never_leaks_secret_or_key_content(monkeypatch):
    secret = "TOPSECRET-SUDO"
    # 真实场景 key 值是「路径」；注入一个带目录的假路径，其文件名不含私钥内容 marker
    key_path_value = "/home/user/.ssh/keys/id_ed25519_phone"
    key_marker = "PRIVATE-KEY-BODY-SECRET"  # 私钥正文敏感串，绝不应出现在返回里
    monkeypatch.setattr(po, "_sudo_pw", lambda: secret)
    monkeypatch.setattr(po, "_dotenv", lambda k: key_path_value if k == "QQ_PHONE_SSH_KEY" else "")
    import os as _os
    monkeypatch.setattr(_os.path, "isfile", lambda p: True)  # 让私钥项判 ok
    monkeypatch.setattr(po, "_tcp_reachable", lambda *a, **k: True)
    monkeypatch.setattr(po, "_probe_wifi_link", lambda: True)
    monkeypatch.setattr(po, "_audit", lambda *a: None)

    r = po.connect_diagnose()
    blob = str(r)
    assert secret not in blob, "sudo 口令绝不进诊断返回"
    assert key_marker not in blob, "私钥内容绝不进诊断返回（只回显路径）"
    # 路径本身可回显，便于排障
    assert any(c["name"] == "SSH 私钥" for c in r["checks"])
    assert any(c["name"] == "USB 链路 (172.16.42.1)" for c in r["checks"])


def test_diagnose_overall_false_when_usb_down(monkeypatch):
    monkeypatch.setattr(po, "_sudo_pw", lambda: "pw")
    monkeypatch.setattr(po, "_dotenv", lambda k: "")  # 默认私钥路径
    monkeypatch.setattr(po, "_tcp_reachable", lambda *a, **k: False)
    monkeypatch.setattr(po, "_probe_wifi_link", lambda: True)
    monkeypatch.setattr(po, "_audit", lambda *a: None)
    r = po.connect_diagnose()
    assert r["overall"] is False
    usb = [c for c in r["checks"] if c["name"].startswith("USB")][0]
    assert usb["ok"] is False and usb["hint"], "USB 不可达要给修复提示"


def test_tcp_reachable_local_listener(monkeypatch):
    """开一个本机监听端口，验证 TCP 探测真能判可达。"""
    import socket
    import threading
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    t = threading.Thread(target=lambda: (srv.accept(), srv.close()), daemon=True)
    t.start()
    assert po._tcp_reachable("127.0.0.1", port, timeout=2) is True
    assert po._tcp_reachable("127.0.0.1", 1, timeout=1) is False
