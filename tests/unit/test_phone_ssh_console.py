# -*- coding: utf-8 -*-
"""phone_ops.ssh_console —— 官方页「SSH 控制端」的契约测试（2026-11-30）。

背景：这个页能把命令送到手机上执行，所以它守的不是「好不好用」，而是三条底线：
  1. 危险命令**在黑名单就被拦下，绝不能真发到 ssh**（reboot / mkfs / rm -rf / 等）。
     多行脚本放开之后仍要拦得住 —— 换行是黑名单前缀类 `\\s` 的一部分。
  2. sudo 口令只走 stdin：不进远端脚本、不进 argv、不进审计。
  3. cwd / rc 要用行尾标记回传，非 0 要让前端能标红 —— 别把失败显示成「没输出」。

全程 monkeypatch `_ssh`，不连手机、不发网络。
"""
import subprocess
import sys
from unittest.mock import patch

import pytest

from server import phone_ops as po


class _Proc:
    def __init__(self, rc, out, err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


@pytest.fixture()
def calls(monkeypatch):
    """拦掉真实 ssh 和真实审计，记录调用。"""
    rec = {"ssh": [], "audit": []}

    def fake_ssh(args, stdin=None, timeout=None):
        rec["ssh"].append({"args": args, "stdin": stdin, "timeout": timeout})
        return _Proc(0, "", "")

    monkeypatch.setattr(po, "_ssh", fake_ssh)
    monkeypatch.setattr(po, "_audit", lambda action, detail, ok: rec["audit"].append((action, detail, ok)))
    return rec


# --- 1. 危险命令必须原地拒绝 ------------------------------------------------

@pytest.mark.parametrize("cmd", [
    "reboot",
    "sudo reboot now",
    "mkfs.ext4 /dev/sda1",
    "dd if=/dev/zero of=/dev/mmcblk0",
    "rm -rf /",
    "echo hi; reboot",
])
def test_dangerous_commands_never_reach_ssh(calls, cmd):
    r = po.ssh_console(cmd)
    assert r["ok"] is False and r.get("blocked") is True, cmd
    assert calls["ssh"] == [], "危险命令被放到了 ssh 上：%s" % cmd
    assert calls["audit"] and "BLOCKED" in calls["audit"][0][1]


def test_dangerous_after_newline_is_still_blocked(calls):
    """放开多行脚本后的关键回归：换行不能成为绕过黑名单的缝。"""
    r = po.ssh_console("echo 开始\nreboot\n")
    assert r["ok"] is False and r.get("blocked") is True
    assert calls["ssh"] == []


def test_multiline_script_is_allowed(calls):
    """反过来：正常多行脚本必须放行（SSH 控制端的主要用法之一）。"""
    r = po.ssh_console("cd /tmp\necho a\necho b")
    assert r["ok"] is True, r
    assert len(calls["ssh"]) == 1


# --- 2. sudo 口令只走 stdin ------------------------------------------------

def test_sudo_password_only_on_stdin(calls, monkeypatch):
    monkeypatch.setattr(po, "_sudo_pw", lambda: "S3cret-PW")
    r = po.ssh_console("sudo id -un")
    assert r["ok"] is True and r["sudo"] is True
    call = calls["ssh"][0]
    remote_script = call["args"][0]
    # 口令不能出现在远端脚本 / 参数里
    assert "S3cret-PW" not in remote_script
    assert all("S3cret-PW" not in str(a) for a in call["args"])
    # 必须经 stdin 喂，且远端已补上静默的 -S -p ''
    assert call["stdin"] == "S3cret-PW\n"
    assert "sudo -S -p ''" in remote_script
    # 审计里也不许有口令
    assert all("S3cret-PW" not in d for _, d, _ in calls["audit"])


def test_non_sudo_command_sends_no_stdin(calls):
    po.ssh_console("ls -1 /home/pmos | head -3")
    assert calls["ssh"][0]["stdin"] is None
    assert "sudo" not in calls["ssh"][0]["args"][0]


def test_sudo_already_having_dash_s_is_not_doubled(calls):
    po.ssh_console("sudo -S -p '' id -u")
    script = calls["ssh"][0]["args"][0]
    assert script.count("sudo -S") == 1, "已经有 -S 时不该再补一次：%r" % script


# --- 3. rc / cwd 回传 ------------------------------------------------------

def test_rc_and_cwd_markers_are_parsed_and_stripped(calls, monkeypatch):
    def fake_ssh(args, stdin=None, timeout=None):
        calls["ssh"].append({"args": args})
        return _Proc(0, "文件1\n文件2\n\n@@QRC@@7\n@@QPWD@@/home/pmos/qq_bridge\n", "")

    monkeypatch.setattr(po, "_ssh", fake_ssh)
    r = po.ssh_console("ls", cwd="/home/pmos")
    assert r["rc"] == 7, "非 0 退出码必须原样回传，前端要靠它标红"
    assert r["cwd"] == "/home/pmos/qq_bridge", "cwd 必须跟着变，否则 cd 白输"
    assert "@@QRC@@" not in r["out"] and "@@QPWD@@" not in r["out"]
    assert r["out"].strip() == "文件1\n文件2"


def test_missing_markers_fall_back_to_ssh_rc(calls, monkeypatch):
    """命令里 exit 了 / 标记没打出来时，退回 ssh 自己的 returncode，不臆造 0。"""
    monkeypatch.setattr(po, "_ssh", lambda *a, **k: _Proc(3, "a\nb\n", ""))
    r = po.ssh_console("echo a\necho b\nexit 3")
    assert r["rc"] == 3
    assert r["out"].strip() == "a\nb"


def test_empty_output_is_flagged(calls):
    r = po.ssh_console("true")
    assert r["ok"] is True and r["empty"] is True, \
        "rc=0 且无输出要显式打标：本机 ssh 偶发空 stdout，不能让用户以为是命令没执行"


def test_unsafe_cwd_is_neutralized_to_home(calls):
    """cwd 会被拼进远端 `cd`，绝不能让它带 shell 元字符。"""
    r = po.ssh_console("pwd", cwd='; rm -rf /tmp/x')
    assert r["cwd"] == "~"
    assert "rm -rf" not in calls["ssh"][0]["args"][0], "危险 cwd 被拼进了远端脚本"


def test_cwd_is_prefixed_into_remote_script(calls):
    po.ssh_console("pwd", cwd="/mnt/data17")
    assert "cd /mnt/data17" in calls["ssh"][0]["args"][0]


def test_empty_command_is_rejected_without_ssh(calls):
    assert po.ssh_console("   ")["ok"] is False
    assert calls["ssh"] == []


# --- 4. 来源门禁：8099 监听 0.0.0.0，控制台不能对整网敞开 --------------------

class _H:
    def __init__(self, ip):
        self.client_address = (ip, 54321)


def test_client_gate_allows_loopback_only_by_default(monkeypatch):
    monkeypatch.delenv("PHONE_SSH_ALLOW_LAN", raising=False)
    import web_app  # 模块级只有常量定义，main() 在 __main__ 守卫里

    assert web_app._phone_ssh_client_allowed(_H("127.0.0.1")) is True
    assert web_app._phone_ssh_client_allowed(_H("::1")) is True
    assert web_app._phone_ssh_client_allowed(_H("192.168.0.9")) is False, \
        "默认不许局域网直接执行命令"


def test_client_gate_can_be_opened_explicitly(monkeypatch):
    monkeypatch.setenv("PHONE_SSH_ALLOW_LAN", "1")
    import web_app

    assert web_app._phone_ssh_client_allowed(_H("192.168.0.9")) is True


def test_client_gate_fails_closed_on_bad_handler(monkeypatch):
    """拿不到来源就拒绝（fail-closed），别默认放行。"""
    monkeypatch.delenv("PHONE_SSH_ALLOW_LAN", raising=False)
    import web_app

    class _Bad:
        client_address = None

    assert web_app._phone_ssh_client_allowed(_Bad()) is False
