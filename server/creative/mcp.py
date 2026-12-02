# -*- coding: utf-8 -*-
"""创意工坊·MCP 集成（M3：角色可挂外部工具协议）。

依据《创意工坊·M3（MCP 集成）详细设计》§2 / §3，及《角色系统与模型下拉_规划》§5 M3。
  - MCP 负责「系统执行能力」（外部 API / DB / 工具调用），与 M2 的 Skills
    （任务能力封装）叠加，构成角色完整能力：角色 = system_prompt + skills + mcp。
  - **首版范围（挂载点）**：注册 + 发现（tools/list）+ 角色绑定 + 工具清单注入
    system_prompt。**真实 tools/call 业务调用后置**（设计文档 §0 / §7#2）。

范式对齐：与 `creative.skills` / `creative.roles` 同构——本文件只提供
`ensure_mcp_tables(conn)` + 纯逻辑 CRUD/discover，由 `db.py` 建表阶段调用 ensure，
由 `_creative_extras.py` 的 `register(api)` 挂端点（遵守 routers.py 外观红线）。

【红线】
  · CLOSE-02 禁止静默吞：discover 失败必须抛 MCPOfflineError，由端点层转 ApiError("MCP_OFFLINE")。
  · REDUN 外部超时：discover 显式 30s 超时。
  · LOG-04 日志脱敏：env_json / auth_json 含 API_KEY，禁止原样落日志。
"""
import json
import time
import uuid
import logging
import asyncio
import os

logger = logging.getLogger("creative.mcp")


#: discover 显式超时（秒）。REDUN 红线：外部调用必须有超时，不能无限等。
DISCOVER_TIMEOUT = 30

#: 允许的传输类型
TRANSPORTS = ("http", "stdio")


class MCPOfflineError(Exception):
    """MCP 服务不可达（连接 / 握手失败或超时）。端点层转 ApiError("MCP_OFFLINE")。"""


def ensure_mcp_tables(conn):
    """建 creative_mcp_servers 表（幂等，对既有库无创）。"""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_mcp_servers (
             server_id    TEXT PRIMARY KEY,
             name         TEXT NOT NULL,
             transport    TEXT NOT NULL,
             endpoint     TEXT,
             command      TEXT,
             args_json    TEXT,
             env_json     TEXT,
             auth_json    TEXT,
             status       TEXT DEFAULT 'unknown',
             tools_json   TEXT,
             scopes_json  TEXT NOT NULL DEFAULT '[]',
             note         TEXT,
             created_at   INTEGER,
             updated_at   INTEGER
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_creative_mcp_name ON creative_mcp_servers(name)"
    )
    # 兼容老表：补 scopes_json 列
    try:
        conn.execute("ALTER TABLE creative_mcp_servers ADD COLUMN scopes_json TEXT NOT NULL DEFAULT '[]'")
    except Exception:
        pass


def _safe_err(e):
    """异常转可日志字符串（LOG-04：env/auth 等敏感值不落日志，只留异常类型与摘要）。"""
    return "%s: %s" % (type(e).__name__, str(e)[:300])


def _row_to_dict(row):
    if not row:
        return None
    d = dict(row)
    for k in ("args_json", "env_json", "auth_json", "tools_json", "scopes_json"):
        raw = d.get(k)
        if not raw:
            if k == "scopes_json":
                d["scopes"] = []
            else:
                d[k] = [] if k in ("args_json", "tools_json") else {}
            continue
        try:
            if k == "scopes_json":
                d["scopes"] = json.loads(raw)
            else:
                d[k] = json.loads(raw)
        except Exception:
            if k == "scopes_json":
                d["scopes"] = []
            else:
                d[k] = [] if k in ("args_json", "tools_json") else {}
    return d


def list_servers(conn):
    """返回全部 MCP 服务（含缓存的 tools_json 与 status）。"""
    rows = conn.execute(
        "SELECT * FROM creative_mcp_servers ORDER BY created_at ASC"
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_server(conn, server_id):
    row = conn.execute(
        "SELECT * FROM creative_mcp_servers WHERE server_id=?", (server_id,)
    ).fetchone()
    return _row_to_dict(row)


def register_server(conn, data):
    """注册一个 MCP 服务。data: {name, transport, endpoint?, command?, args?, env?, auth?, scopes?, note?}

    校验：name 必填且不重复；transport ∈ {http, stdio}；
          http 必填 endpoint，stdio 必填 command。
    失败抛 ValueError（端点层转 ApiError）。
    """
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("name")
    transport = (data.get("transport") or "").strip().lower()
    if transport not in TRANSPORTS:
        raise ValueError("transport")
    endpoint = (data.get("endpoint") or "").strip()
    command = (data.get("command") or "").strip()
    if transport == "http" and not endpoint:
        raise ValueError("endpoint")
    if transport == "stdio" and not command:
        raise ValueError("command")
    dup = conn.execute(
        "SELECT 1 FROM creative_mcp_servers WHERE name=?", (name,)
    ).fetchone()
    if dup:
        raise ValueError("name_dup")

    now = int(time.time())
    server_id = "mcp_" + uuid.uuid4().hex[:16]
    args = data.get("args") or []
    if not isinstance(args, (list, tuple)):
        args = [args]
    scopes = data.get("scopes") if isinstance(data.get("scopes"), (list, tuple)) else []
    scopes = [str(x).strip() for x in scopes if str(x).strip()]
    conn.execute(
        """INSERT INTO creative_mcp_servers
           (server_id, name, transport, endpoint, command, args_json,
            env_json, auth_json, status, tools_json, scopes_json, note, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            server_id, name, transport, endpoint or None, command or None,
            json.dumps([str(a) for a in args], ensure_ascii=False),
            json.dumps(data.get("env") or {}, ensure_ascii=False),
            json.dumps(data.get("auth") or {}, ensure_ascii=False),
            "unknown", "[]",
            json.dumps(scopes, ensure_ascii=False),
            (data.get("note") or "").strip(), now, now,
        ),
    )
    conn.commit()
    return get_server(conn, server_id)


def delete_server(conn, server_id):
    """删除 MCP 服务。返回删除计数（0 = 不存在）。"""
    if not get_server(conn, server_id):
        return 0
    conn.execute("DELETE FROM creative_mcp_servers WHERE server_id=?", (server_id,))
    conn.commit()
    return 1


def set_server_status(conn, server_id, status, tools=None):
    """写回探活结果与工具清单缓存。返回更新后的 server（不存在返回 None）。"""
    s = get_server(conn, server_id)
    if not s:
        return None
    now = int(time.time())
    if tools is None:
        conn.execute(
            "UPDATE creative_mcp_servers SET status=?, updated_at=? WHERE server_id=?",
            (status, now, server_id),
        )
    else:
        conn.execute(
            "UPDATE creative_mcp_servers SET status=?, tools_json=?, updated_at=? WHERE server_id=?",
            (status, json.dumps(tools, ensure_ascii=False), now, server_id),
        )
    conn.commit()
    return get_server(conn, server_id)


def validate_mcp_ids(conn, server_ids):
    """校验 server_id 列表全部存在。返回 (ok, missing_list)。"""
    if not server_ids:
        return True, []
    missing = [sid for sid in server_ids if not get_server(conn, sid)]
    return (len(missing) == 0), missing


# ----------------------------------------------------------------------
# discover：连接 MCP server 拉取工具清单（tools/list）
# ----------------------------------------------------------------------
def _tool_schema(t):
    """取工具入参 schema。

    MCP SDK v2 起字段由 `inputSchema` 更名为 `input_schema`（fastmcp 4.x 对旧名
    有 DeprecationWarning），两种命名都兼容，避免升级后告警或取不到值。
    """
    for attr in ("input_schema", "inputSchema"):
        v = getattr(t, attr, None)
        if v is not None:
            return v
    return None


async def discover_server_async(data):
    """异步探活 + 拉工具清单。返回 {"status":"online","tools":[{name,description,schema}]}。

    失败抛 MCPOfflineError（连接/握手/超时），参数不合法抛 ValueError。
    客户端：fastmcp.Client（自动按 url / stdio config 推断传输）。
    """
    transport = (data.get("transport") or "").strip().lower()
    if transport not in TRANSPORTS:
        raise ValueError("transport")
    try:
        from fastmcp import Client
    except Exception as e:  # 依赖缺失必须显式暴露，禁止静默降级为「无工具」
        raise MCPOfflineError("fastmcp_unavailable: %s" % _safe_err(e))

    if transport == "http":
        endpoint = (data.get("endpoint") or "").strip()
        if not endpoint:
            raise ValueError("endpoint")
        headers = data.get("auth") or {}
        try:
            client = Client(endpoint, headers=headers, timeout=DISCOVER_TIMEOUT)
        except TypeError:
            # 旧版 Client 不接受 headers/timeout 关键字 → 降级为仅 URL
            client = Client(endpoint)
    else:
        command = (data.get("command") or "").strip()
        if not command:
            raise ValueError("command")
        cfg = {
            "mcpServers": {
                "mcp": {
                    "command": command,
                    "args": list(data.get("args") or []),
                    "env": dict(data.get("env") or {}),
                }
            }
        }
        try:
            client = Client(cfg, timeout=DISCOVER_TIMEOUT)
        except TypeError:
            client = Client(cfg)

    try:
        async with client:
            tools = await client.list_tools()
    except Exception as e:
        raise MCPOfflineError(_safe_err(e))

    out = []
    for t in tools or []:
        out.append({
            "name": getattr(t, "name", "") or "",
            "description": getattr(t, "description", "") or "",
            "schema": _tool_schema(t),
        })
    return {"status": "online", "tools": out}


def discover_server(data):
    """同步包装（供 pytest 等同步场景使用）。端点层请用 discover_server_async。"""
    return asyncio.run(discover_server_async(data))


def mcp_system_extra(conn, server_ids):
    """把角色绑定的 server_id 列表，拼成追加到 system_prompt 的「MCP 工具」段。

    与 M2 `skills_system_extra` 同构。返回字符串（空串表示未绑定或查不到）。
    """
    if not server_ids:
        return ""
    parts = []
    for sid in server_ids:
        s = get_server(conn, sid)
        if not s:
            continue
        tools = s.get("tools_json") or []
        if tools:
            desc = "、".join(
                "%s（%s）" % (t.get("name") or "?", (t.get("description") or "")[:40])
                for t in tools[:12]
            )
        else:
            desc = "（尚未发现工具，需先探活）"
        parts.append("- %s：%s" % (s.get("name"), desc))
    if not parts:
        return ""
    return "\n# 角色 MCP 工具\n" + "\n".join(parts)


# ----------------------------------------------------------------------
# 内置默认 MCP（M3 规划 §0：「内置 MCP server 占位，先 mock」）
# ----------------------------------------------------------------------
BUILTIN_SERVER_ID = "mcp_builtin_toolbox"


def seed_builtin_server(conn):
    """灌入内置 MCP 工具箱并给内置角色默认绑定（全部幂等，可重复执行）。

    1. 注册 `mcp_builtin_toolbox`（stdio 拉起 server/tools/toolbox_mcp_server.py，
       command 用当前解释器绝对路径——后端 venv 内含 fastmcp）。
    2. 首次 seed 即探活一次，把工具清单写回缓存（失败置 unknown，不阻断启动）。
    3. 内置角色 `mcp_json` 为空 → 默认绑定工具箱（用户改过则绝不覆盖）。
    返回 {seeded: bool, probed: bool}。
    """
    import sys as _sys
    seeded = False
    row = conn.execute(
        "SELECT 1 FROM creative_mcp_servers WHERE server_id=?", (BUILTIN_SERVER_ID,)
    ).fetchone()
    if not row:
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "tools", "toolbox_mcp_server.py")
        now = int(time.time())
        conn.execute(
            """INSERT INTO creative_mcp_servers
               (server_id, name, transport, endpoint, command, args_json,
                env_json, auth_json, status, tools_json, scopes_json, note, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                BUILTIN_SERVER_ID, "创意工具箱", "stdio", None, _sys.executable,
                json.dumps([script], ensure_ascii=False), "{}", "{}",
                "unknown", "[]", "[]",
                "内置占位 MCP（可注销后接真实外部服务）", now, now,
            ),
        )
        conn.commit()
        seeded = True

    # 内置角色默认绑定（仅当从未绑定过，尊重用户修改）
    for rid in ("cr_builtin_painter", "cr_builtin_writer"):
        r = conn.execute(
            "SELECT mcp_json FROM creative_roles WHERE role_id=?", (rid,)
        ).fetchone()
        if r and (r["mcp_json"] or "[]") in ("", "[]", None):
            conn.execute(
                "UPDATE creative_roles SET mcp_json=? WHERE role_id=?",
                (json.dumps([BUILTIN_SERVER_ID], ensure_ascii=False), rid),
            )
    conn.commit()

    # 首次 seed 顺手探活写回工具清单（失败不阻断启动，前端/角色卡可再探）
    probed = False
    s = get_server(conn, BUILTIN_SERVER_ID)
    if s and s.get("status") != "online":
        try:
            res = discover_server({
                "transport": "stdio", "command": s.get("command"),
                "args": s.get("args_json") or [],
            })
            set_server_status(conn, BUILTIN_SERVER_ID, res["status"], res["tools"])
            probed = True
        except Exception as e:
            logger.warning("[mcp] builtin toolbox probe failed (non-fatal): %s", e)
    return {"seeded": seeded, "probed": probed}
