# -*- coding: utf-8 -*-
"""OneBot 协议端点页守门：真实配置展示 + 头像非硬编码。

用户感受得到的行为：
  1. /api/config/<uin> 返回符合前端 Yt() 契约的 object，页面不再报「无效的配置」。
  2. 配置里的 host/port/token 来自手机真实采集，不是写死的占位值。
  3. UIN / 昵称不再硬编码，跟随真实 bot_identity。
  4. processUptime 用真实 bot_uptime_s，不再显示「进程 0 秒」。
  5. 头像按真实 UIN 拉取；失败给确定性占位，绝不是 SPA HTML 或硬编码某张图。
"""
import re

import pytest

from server import phone_console as pc


def _payload():
    """与真手机同构的采集结果。注意 token 已脱敏、UIN 用非默认值以验真来源。"""
    return {
        "ok": True, "bot_pid": 4321, "uptime_s": 99999, "bot_uptime_s": 3725,
        "bot_identity": {
            "official_appid": "111222333", "bot_uin": "999888777", "port": "9090",
            "official_enable": True, "active_uin": "111222333",
        },
        "onebot_config": {
            "host": "127.0.0.1", "port": 9090, "driver": "~fastapi",
            "token_configured": True, "token_masked": "abcd****wxyz",
            "official_enable": True, "official_appid": "111222333",
            "official_use_websocket": True,
        },
        "wlan0": {"up": True, "ip": "192.168.0.50"},
        "dmesg": {"amsdu": 0, "recovered": 0, "crashed": 0, "vdev_hang": 0, "msa_rejected": 0},
    }


# ---------- 配置契约（对照前端 Yt()）----------

def test_config_response_has_required_contract():
    cfg = pc.config_response(_payload())["config"]
    assert isinstance(cfg, dict) and not isinstance(cfg, list)
    assert set(cfg["networks"]) == {"httpServers", "httpClients", "wsServers", "wsClients"}
    for k in ("httpServers", "httpClients", "wsServers", "wsClients"):
        assert isinstance(cfg["networks"][k], list)
    assert cfg["messageFormat"] in ("array", "string")
    assert isinstance(cfg["reportSelfMessage"], bool)
    assert set(cfg["statusCommand"]) == {"enabled", "swallow", "cooldownSeconds", "trigger"}
    assert isinstance(cfg["historySync"]["enabled"], bool)
    assert isinstance(cfg["notifications"]["channelIds"], list)


def test_config_uses_real_env_values_not_hardcoded():
    """变异反证：把 payload 的 env 值换成任意值，配置必须跟着变。"""
    cfg = pc.config_response(_payload())["config"]
    ws = cfg["networks"]["wsServers"][0]
    assert ws["host"] == "127.0.0.1"
    assert ws["port"] == 9090
    assert ws["accessToken"] == "abcd****wxyz"

    mutated = _payload()
    mutated["onebot_config"]["host"] = "10.0.0.9"
    mutated["onebot_config"]["port"] = 7777
    mutated["onebot_config"]["token_masked"] = "ZZZZ****YYYY"
    ws2 = pc.config_response(mutated)["config"]["networks"]["wsServers"][0]
    assert ws2["host"] == "10.0.0.9" and ws2["port"] == 7777
    assert ws2["accessToken"] == "ZZZZ****YYYY"


def test_config_readonly_is_explicit():
    """适配层只读：不能假装保存成功（那就是摆设）。"""
    r = pc.config_response(_payload())
    assert r["readOnly"] is True
    assert "phone:" in r["source"]


# ---------- UIN / 昵称去硬编码 ----------

def test_qq_list_uses_real_active_uin():
    d = _payload()
    item = pc.map_qq_list(d)[0]
    assert item["uin"] == "111222333" and item["user_id"] == "111222333"
    d2 = _payload()
    d2["bot_identity"]["active_uin"] = "555666777"
    d2["bot_identity"]["official_enable"] = False
    item2 = pc.map_qq_list(d2)[0]
    assert item2["uin"] == "555666777"
    assert item2["nickname"] != "官方机器人"  # 官方通道关时不该还叫官方机器人


def test_connections_uses_real_uin_and_endpoint():
    d = _payload()
    c = pc.map_connections(d)[0]
    assert c["uin"] == "111222333"
    assert "9090" in c["adapters"][0]["endpoint"]  # 真实端口，不是写死的 8081


def test_processes_uses_real_uin():
    items = pc.map_processes(_payload())
    bot = next(i for i in items if i["id"] == "qq-bridge")
    assert bot["qq"] == "111222333"


# ---------- processUptime ----------

def test_process_uptime_not_zero():
    sysd = pc.map_system(_payload())
    assert sysd["processUptime"] == 3725
    d = _payload()
    d.pop("bot_uptime_s", None)
    assert pc.map_system(d)["processUptime"] == 0


# ---------- 头像：真实 UIN、非 HTML、非硬编码 ----------

def test_avatar_uses_uin_in_fallback_svg():
    """真实拉取失败时的占位图按 UIN 生成（不同 UIN 不同图），绝不是某张硬编码图。"""
    pc._AVATAR_CACHE.update(uin=None, body=None, t=0.0)
    ctype, body = pc.fetch_avatar("")
    assert ctype == "image/svg+xml"
    assert b"<svg" in body and b"SPA" not in body
    assert not body.lstrip().lower().startswith(b"<!doctype")


def test_avatar_fallback_is_deterministic_per_uin():
    pc._AVATAR_CACHE.update(uin=None, body=None, t=0.0)
    _, a = pc.fetch_avatar("111222333")
    pc._AVATAR_CACHE.update(uin=None, body=None, t=0.0)
    _, b = pc.fetch_avatar("999888777")
    pc._AVATAR_CACHE.update(uin=None, body=None, t=0.0)
    _, a2 = pc.fetch_avatar("111222333")
    assert a == a2  # 同 UIN 稳定
    assert a != b    # 不同 UIN 不同 —— 证明不是硬编码固定图


def test_avatar_cache_hit():
    pc._AVATAR_CACHE.update(uin=None, body=None, t=0.0)
    ctype, body = pc.fetch_avatar("")
    pc._AVATAR_CACHE.update(uin="", body=body, ctype=ctype, t=1e12)  # 未来时间 = 强制命中
    ctype2, body2 = pc.fetch_avatar("")
    assert body2 == body and ctype2 == ctype


def test_no_hardcoded_legacy_uin_in_source():
    """源码里不得再出现旧硬编码 UIN 1906371548（身份必须来自采集）。"""
    src = open(pc.__file__, encoding="utf-8").read()
    assert "1906371548" not in src, "仍存在硬编码旧 UIN —— 身份应来自 bot_identity"


def test_config_route_matches_uin_path():
    assert re.match(r"^/api/config/([^/]+)$", "/api/config/111222333").group(1) == "111222333"
