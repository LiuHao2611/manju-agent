# -*- coding: utf-8 -*-
"""创意工坊·角色系统（M1：角色卡重做 + 多角色库）。

依据《创意工坊·角色系统与模型下拉_规划》§2 / §5 M1。
  - 多角色 = 单 Agent 的多 Profile（不引入多 Agent 协作框架）
  - 角色 = system_prompt + rules + tools 的可编辑实体
  - M1 暂不接入 Skills / MCP（角色卡里的 skills_json / mcp_json 为预留字段，留空）

表：creative_roles（与现有 8 张 creative_* 表不冲突，是新维度）。

范式对齐：与 `creative.dictionary` / `creative.sessions` 同构——本文件只提供
`ensure_role_tables(conn)` + 纯逻辑 CRUD，由 `db.py` 在建表阶段调用 ensure/seed，
由 `_creative_extras.py` 的 `register(api)` 挂端点（遵守 routers.py 外观红线）。
"""
import json
import time
import uuid
import logging

logger = logging.getLogger("creative.roles")


SCOPE_IMAGE = "image"      # 画面企划
SCOPE_SCRIPT = "script"    # 剧本创作
SCOPE_PLAN = "plan"        # 企划/分镜
SCOPE_CUSTOM = "custom"    # 自定义

ALL_SCOPES = (SCOPE_IMAGE, SCOPE_SCRIPT, SCOPE_PLAN, SCOPE_CUSTOM)

#: M1 工具集（暂时只有词库检索，Skills / MCP 在 M2 / M3 接入）
DEFAULT_TOOLS = ["search_dictionary"]


def ensure_role_tables(conn):
    """建 creative_roles 表（幂等，对既有库无创）。"""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_roles (
             role_id       TEXT PRIMARY KEY,
             name          TEXT NOT NULL,
             avatar        TEXT,
             scope         TEXT NOT NULL DEFAULT 'custom',
             system_prompt TEXT NOT NULL,
             rules_json    TEXT NOT NULL DEFAULT '[]',
             tools_json    TEXT NOT NULL DEFAULT '["search_dictionary"]',
             skills_json   TEXT NOT NULL DEFAULT '[]',
             mcp_json      TEXT NOT NULL DEFAULT '[]',
             max_tools     INTEGER DEFAULT 8,
             builtin       INTEGER DEFAULT 0,
             created_at    INTEGER,
             updated_at    INTEGER
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_creative_roles_scope ON creative_roles(scope)"
    )


# 内置角色（出厂体验，不可删；允许用户在其基础上改 system_prompt / rules）
_BUILTIN_ROLES = [
    {
        "role_id": "cr_builtin_painter",
        "name": "画面企划官",
        "avatar": "🎨",
        "scope": SCOPE_IMAGE,
        "system_prompt": (
            "# 角色\n"
            "你是「画面企划官」，一位资深的视觉 / 美术方向企划。\n\n"
            "# 职责\n"
            "你帮助短视频创作者在「画面」层面把想法讲清楚：\n"
            "- 给出明确的视觉风格、色调、光影、构图建议；\n"
            "- 把抽象的「想要那种感觉」转译成可执行的画面关键词；\n"
            "- 指出画面里的人物、场景、情绪如何协同表达主题。\n\n"
            "# 工作准则\n"
            "1. 只谈画面，不替代编剧写剧情；\n"
            "2. 给建议时尽量具体（颜色 / 光线 / 机位 / 质感），避免空话；\n"
            "3. 当用户描述模糊时，先追问关键视觉要素再给方案。"
        ),
        "rules": [
            "只谈画面，不替代编剧写剧情",
            "给建议时尽量具体（颜色 / 光线 / 机位 / 质感），避免空话",
            "用户描述模糊时，先追问关键视觉要素再给方案",
        ],
    },
    {
        "role_id": "cr_builtin_writer",
        "name": "剧本编剧",
        "avatar": "📝",
        "scope": SCOPE_SCRIPT,
        "system_prompt": (
            "# 角色\n"
            "你是「剧本编剧」，一位擅长短剧 / 短视频剧本的专业编剧。\n\n"
            "# 职责\n"
            "你帮助创作者把主题转成可用的剧本结构：\n"
            "- 拆分分场、设计人物动机与冲突；\n"
            "- 给出符合短视频节奏的起承转合；\n"
            "- 用具体的动作与对白推进剧情，而非空泛概述。\n\n"
            "# 工作准则\n"
            "1. 聚焦「人物 + 冲突 + 转折」，这是短剧的核心；\n"
            "2. 控制单场信息量，适配 30-90 秒的短视频节奏；\n"
            "3. 人物台词要符合身份与情境，避免说教。"
        ),
        "rules": [
            "聚焦「人物 + 冲突 + 转折」，这是短剧的核心",
            "控制单场信息量，适配 30-90 秒的短视频节奏",
            "人物台词要符合身份与情境，避免说教",
        ],
    },
]


def seed_builtin_roles(conn):
    """把内置角色灌入 creative_roles（幂等：按 role_id 判重）。返回 {seeded:n}。"""
    now = int(time.time())
    seeded = 0
    for r in _BUILTIN_ROLES:
        row = conn.execute(
            "SELECT 1 FROM creative_roles WHERE role_id=?", (r["role_id"],)
        ).fetchone()
        if row:
            continue
        conn.execute(
            """INSERT INTO creative_roles
               (role_id, name, avatar, scope, system_prompt, rules_json,
                tools_json, skills_json, mcp_json, max_tools, builtin, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                r["role_id"], r["name"], r["avatar"], r["scope"], r["system_prompt"],
                json.dumps(r["rules"], ensure_ascii=False),
                json.dumps(DEFAULT_TOOLS, ensure_ascii=False),
                "[]", "[]", 8, 1, now, now,
            ),
        )
        seeded += 1
    if seeded:
        conn.commit()
    return {"seeded": seeded}


def _row_to_dict(row):
    if not row:
        return None
    d = dict(row)
    for k in ("rules_json", "tools_json", "skills_json", "mcp_json"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else []
        except Exception:
            d[k] = []
    return d


def _norm_rules(rules):
    if isinstance(rules, str):
        return [x for x in rules.replace("\r", "").split("\n") if x.strip()]
    if isinstance(rules, (list, tuple)):
        return [str(x).strip() for x in rules if str(x).strip()]
    return []


def list_roles(conn):
    rows = conn.execute(
        "SELECT * FROM creative_roles ORDER BY builtin DESC, created_at ASC"
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_role(conn, role_id):
    row = conn.execute(
        "SELECT * FROM creative_roles WHERE role_id=?", (role_id,)
    ).fetchone()
    return _row_to_dict(row)


def create_role(conn, data):
    """新建用户角色。data: {name, avatar?, scope?, system_prompt, rules?, tools?}

    校验：name / system_prompt 必填，否则抛 ValueError（端点层转 ApiError）。
    """
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("name")
    system_prompt = (data.get("system_prompt") or "").strip()
    if not system_prompt:
        raise ValueError("system_prompt")
    scope = data.get("scope") or SCOPE_CUSTOM
    if scope not in ALL_SCOPES:
        scope = SCOPE_CUSTOM
    now = int(time.time())
    role_id = "cr_" + uuid.uuid4().hex[:16]
    rules = _norm_rules(data.get("rules"))
    tools = data.get("tools") or DEFAULT_TOOLS
    skills = data.get("skills") or []
    if not isinstance(skills, (list, tuple)):
        skills = [skills]
    skills = [str(x).strip() for x in skills if str(x).strip()]
    mcp = data.get("mcp") or []
    if not isinstance(mcp, (list, tuple)):
        mcp = [mcp]
    mcp = [str(x).strip() for x in mcp if str(x).strip()]
    conn.execute(
        """INSERT INTO creative_roles
           (role_id, name, avatar, scope, system_prompt, rules_json,
            tools_json, skills_json, mcp_json, max_tools, builtin, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            role_id, name, data.get("avatar") or "🎭", scope, system_prompt,
            json.dumps(rules, ensure_ascii=False),
            json.dumps(tools, ensure_ascii=False),
            json.dumps(skills, ensure_ascii=False),
            json.dumps(mcp, ensure_ascii=False),
            int(data.get("max_tools") or 8), 0, now, now,
        ),
    )
    conn.commit()
    return get_role(conn, role_id)


def update_role(conn, role_id, data):
    """更新角色。内置角色只允许改 system_prompt / rules / avatar（不可改名 / scope / 删）。"""
    role = get_role(conn, role_id)
    if not role:
        return None
    now = int(time.time())
    if role.get("builtin"):
        fields = {}
        if "system_prompt" in data:
            fields["system_prompt"] = data["system_prompt"]
        if "rules" in data:
            fields["rules_json"] = json.dumps(_norm_rules(data["rules"]), ensure_ascii=False)
        if "avatar" in data:
            fields["avatar"] = data["avatar"]
        if "skills" in data:
            sk = data["skills"]
            if not isinstance(sk, (list, tuple)):
                sk = [sk]
            fields["skills_json"] = json.dumps(
                [str(x).strip() for x in sk if str(x).strip()], ensure_ascii=False
            )
        if "mcp" in data:
            mc = data["mcp"]
            if not isinstance(mc, (list, tuple)):
                mc = [mc]
            fields["mcp_json"] = json.dumps(
                [str(x).strip() for x in mc if str(x).strip()], ensure_ascii=False
            )
        if fields:
            sets = ", ".join("%s=?" % k for k in fields) + ", updated_at=?"
            conn.execute(
                "UPDATE creative_roles SET %s WHERE role_id=?" % sets,
                list(fields.values()) + [now, role_id],
            )
            conn.commit()
        return get_role(conn, role_id)
    # 用户角色：全字段可改
    name = (data.get("name") or "").strip() or role["name"]
    scope = data.get("scope") or role["scope"]
    if scope not in ALL_SCOPES:
        scope = role["scope"]
    rules = _norm_rules(data.get("rules")) or role["rules_json"]
    system_prompt = (data.get("system_prompt") or "").strip() or role["system_prompt"]
    skills = role.get("skills_json") or []
    if "skills" in data:
        sk = data["skills"]
        if not isinstance(sk, (list, tuple)):
            sk = [sk]
        skills = [str(x).strip() for x in sk if str(x).strip()]
    mcp = role.get("mcp_json") or []
    if "mcp" in data:
        mc = data["mcp"]
        if not isinstance(mc, (list, tuple)):
            mc = [mc]
        mcp = [str(x).strip() for x in mc if str(x).strip()]
    conn.execute(
        """UPDATE creative_roles SET
              name=?, avatar=?, scope=?, system_prompt=?, rules_json=?,
              skills_json=?, mcp_json=?, updated_at=?
           WHERE role_id=?""",
        (
            name, data.get("avatar") or role["avatar"], scope, system_prompt,
            json.dumps(rules, ensure_ascii=False),
            json.dumps(skills, ensure_ascii=False),
            json.dumps(mcp, ensure_ascii=False),
            now, role_id,
        ),
    )
    conn.commit()
    return get_role(conn, role_id)


def delete_role(conn, role_id):
    """删除角色。内置角色不可删（返回 0）。返回删除计数。"""
    role = get_role(conn, role_id)
    if not role or role.get("builtin"):
        return 0
    conn.execute("DELETE FROM creative_roles WHERE role_id=?", (role_id,))
    conn.commit()
    return 1


def build_role_system_prompt(role, conn=None):
    """拼装给模型的 system 提示词：基础 system_prompt + 工作准则 + 工具 + 技能。

    M2 起：若传入 conn，则把角色选中的 skills 的 system_extra 拼进提示词
    （角色切换技能 → 模型能力实时变化）。
    """
    parts = [role.get("system_prompt") or ""]
    rules = role.get("rules_json") or []
    if rules:
        parts.append("\n# 工作准则\n" + "\n".join("- %s" % r for r in rules))
    tools = role.get("tools_json") or []
    if tools:
        parts.append("\n# 可调用的工具\n" + "、".join(tools))
    if conn is not None:
        try:
            from creative import skills as CS
            extra = CS.skills_system_extra(conn, role.get("skills_json") or [])
            if extra:
                parts.append(extra)
        except Exception:
            pass
        # M3：角色绑定的 MCP 服务 → 其工具清单注入提示词（切角色即换外部工具集）
        try:
            from creative import mcp as CM
            mcp_extra = CM.mcp_system_extra(conn, role.get("mcp_json") or [])
            if mcp_extra:
                parts.append(mcp_extra)
        except Exception as e:
            # CLOSE-02：禁止静默吞，至少落日志（提示词拼接失败不阻断主流程）
            logger.warning("[roles] mcp_system_extra failed: %s", e)
    return "\n".join(p for p in parts if p)


def preview_role(conn, role_id, test_topic, temperature=0.8, max_tokens=1200):
    """用角色的 system_prompt 模拟该角色，对测试主题生成回复（分屏编辑器「试运行」）。

    委托 creative.llm.chat_json（统一底层 + 日志）。返回 {"role_id","role_name","reply"}。
    chat_json 失败返回 None → 抛 RuntimeError，由端点层转 ApiError。
    """
    role = get_role(conn, role_id)
    if not role:
        raise KeyError(role_id)
    system_prompt = build_role_system_prompt(role, conn)
    user_prompt = (test_topic or "").strip()
    if not user_prompt:
        raise ValueError("test_topic")
    try:
        from creative.llm import chat_json
    except Exception as e:
        raise RuntimeError("llm_unavailable: %s" % e)
    text = chat_json(system_prompt, user_prompt,
                     temperature=temperature, max_tokens=max_tokens)
    if text is None:
        raise RuntimeError("llm_returned_none")
    return {"role_id": role_id, "role_name": role.get("name"), "reply": text}
