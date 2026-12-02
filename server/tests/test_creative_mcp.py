# -*- coding: utf-8 -*-
"""创意工坊·MCP 集成（M3）单测。

机器判定：pytest 断言 + 非零退出码（遵守项目铁律，禁止人工读日志判 PASS）。
零模型调用：discover 走本地 mock MCP server（真实 stdio 链路，不造假）。

运行：server/.venv/Scripts/python.exe -m pytest tests/test_creative_mcp.py -v
"""
import sys
import os
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # d:/AI/manju_agent
SERVER = os.path.join(ROOT, "server")
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

from server.db import get_conn
from creative.mcp import (
    ensure_mcp_tables,
    register_server,
    list_servers,
    get_server,
    delete_server,
    validate_mcp_ids,
    set_server_status,
    discover_server,
    MCPOfflineError,
)
from creative import roles as ROLES

#: 验收用 mock MCP server（真实 stdio，暴露 echo_tool / add_tool）
MOCK = os.path.join(SERVER, "tests", "mock_mcp_server.py")


def setup_module(module):
    conn = get_conn()
    try:
        ensure_mcp_tables(conn)
        ROLES.ensure_role_tables(conn)
    finally:
        conn.close()


def _uname():
    return "测试MCP_" + uuid.uuid4().hex[:8]


def test_register_and_list():
    conn = get_conn()
    try:
        name = _uname()
        s = register_server(conn, {"name": name, "transport": "http",
                                   "endpoint": "http://127.0.0.1:9/mcp"})
        assert s["server_id"].startswith("mcp_")
        assert s["status"] == "unknown"
        items = list_servers(conn)
        assert any(x["server_id"] == s["server_id"] for x in items), "列表应含新注册服务"

        # 同名 → ValueError("name_dup")（端点层转 MCP_NAME_DUP）
        try:
            register_server(conn, {"name": name, "transport": "http",
                                   "endpoint": "http://x/mcp"})
            assert False, "同名 MCP 服务应注册失败"
        except ValueError as e:
            assert str(e) == "name_dup"

        # 缺参数 / 非法 transport → ValueError（端点层转 MCP_REGISTER_INVALID）
        bad_cases = [
            {"name": _uname(), "transport": "bad"},
            {"name": _uname(), "transport": "http"},      # 缺 endpoint
            {"name": _uname(), "transport": "stdio"},     # 缺 command
            {"name": "", "transport": "stdio", "command": "python"},  # 缺 name
        ]
        for bad in bad_cases:
            try:
                register_server(conn, bad)
                assert False, "非法参数应注册失败：%s" % bad
            except ValueError:
                pass

        delete_server(conn, s["server_id"])
    finally:
        conn.close()


def test_delete_server():
    conn = get_conn()
    try:
        s = register_server(conn, {"name": _uname(), "transport": "stdio", "command": "python"})
        assert delete_server(conn, s["server_id"]) == 1
        assert delete_server(conn, s["server_id"]) == 0, "重复删除应返回 0"
        assert get_server(conn, s["server_id"]) is None
    finally:
        conn.close()


def test_validate_mcp_ids():
    conn = get_conn()
    try:
        s = register_server(conn, {"name": _uname(), "transport": "stdio", "command": "python"})
        ok, missing = validate_mcp_ids(conn, [s["server_id"]])
        assert ok and not missing
        ok2, missing2 = validate_mcp_ids(conn, [s["server_id"], "mcp_nope"])
        assert (not ok2) and "mcp_nope" in missing2
        assert validate_mcp_ids(conn, [])[0] is True, "空列表视为合法"
        delete_server(conn, s["server_id"])
    finally:
        conn.close()


def test_discover_mock_stdio():
    """真实 stdio 链路：拉起 mock server → list_tools 返回其工具清单。"""
    res = discover_server({"transport": "stdio", "command": sys.executable, "args": [MOCK]})
    assert res["status"] == "online"
    names = [t["name"] for t in res["tools"]]
    for n in ("echo_tool", "add_tool"):
        assert n in names, "mock server 应暴露 %s，实际 %s" % (n, names)

    # 不可达地址必须抛 MCPOfflineError（CLOSE-02：禁止静默吞）
    try:
        discover_server({"transport": "http", "endpoint": "http://127.0.0.1:9/mcp"})
        assert False, "不可达地址应抛 MCPOfflineError"
    except MCPOfflineError:
        pass


def test_role_bind_mcp_and_prompt():
    """角色绑定 MCP → 回读一致 + system_prompt 注入「# 角色 MCP 工具」段。"""
    conn = get_conn()
    sid, rid = None, None
    try:
        s = register_server(conn, {"name": _uname(), "transport": "stdio",
                                   "command": sys.executable, "args": [MOCK]})
        sid = s["server_id"]
        # 探活并把工具清单写回缓存（提示词才能列出工具名）
        res = discover_server({"transport": "stdio", "command": sys.executable, "args": [MOCK]})
        set_server_status(conn, sid, res["status"], res["tools"])

        # ① 新建角色时直接带 mcp → 回读一致
        rname = "测试角色_" + uuid.uuid4().hex[:8]
        role = ROLES.create_role(conn, {"name": rname, "system_prompt": "你是测试角色。",
                                        "mcp": [sid]})
        rid = role["role_id"]
        assert role["mcp_json"] == [sid], "新建角色 mcp_json 应回读为 [%s]，实际 %s" % (sid, role["mcp_json"])

        # ② 内置角色改绑定（走 builtin 更新分支）
        ROLES.update_role(conn, "cr_builtin_painter", {"mcp": [sid]})
        assert ROLES.get_role(conn, "cr_builtin_painter")["mcp_json"] == [sid]

        # ③ 提示词含 MCP 段与具体工具名
        prompt = ROLES.build_role_system_prompt(
            ROLES.get_role(conn, "cr_builtin_painter"), conn)
        assert "# 角色 MCP 工具" in prompt, "提示词应含 MCP 工具段"
        assert "echo_tool" in prompt, "提示词应列出该 server 的工具名"

        # ④ 解绑后 MCP 段消失（验证「切角色 / 改绑定 → 能力即变」）
        ROLES.update_role(conn, "cr_builtin_painter", {"mcp": []})
        prompt2 = ROLES.build_role_system_prompt(
            ROLES.get_role(conn, "cr_builtin_painter"), conn)
        assert "# 角色 MCP 工具" not in prompt2, "解绑后不应再有 MCP 段"
    finally:
        # 无论断言是否失败，都还原内置角色并清理测试数据
        try:
            ROLES.update_role(conn, "cr_builtin_painter", {"mcp": []})
        except Exception:
            pass
        try:
            if rid:
                ROLES.delete_role(conn, rid)
        except Exception:
            pass
        if sid:
            delete_server(conn, sid)
        conn.close()
