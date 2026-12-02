# 创意工坊·M3（MCP 集成）详细设计

> 文档状态：**已按 §7 默认建议实施并验证**（2026-09-10）。首版范围（注册 + 发现 + 角色绑定 + 工具清单注入 system_prompt）已落地并通过 pytest 5/5 + E2E `MCP_VERIFY_OK`；真实 `tools/call` 业务调用按 §7#2 默认后置。
> 落地偏差记录：`MCP_NOT_FOUND` 文档草案编号 40420 已被 `SKILL_NOT_FOUND` 占用，实现顺延为 **40421**；`discover` 端点支持可选 `server_id`，传则把探活状态与工具清单写回缓存（原设计「不持久化」，否则列表永远停在 unknown/无工具）。
> 依赖：M1（角色卡重做 ✅）、M2（Skills 体系 ✅ 已验证）已完成；M3 在 M2 的「角色→能力引用」框架上扩展 MCP 维度。
> 调研依据：`docs/创意工坊_角色系统与模型下拉_规划.md` §3/§5/§8；联网调研见 §1（含参考来源 + 借鉴点 + 适配点，遵守研发准则）。

---

## 0. 目标与首版范围（对齐规划文档 §5 M3 + §8 默认建议）

**目标**：角色可挂外部工具协议（MCP），切角色后工作台的「可用工具集」随之变化——这是用户核心诉求「切换角色后整个工作台的 skills 还有 mcp 都完全不一样了」的 MCP 半边。

**首版范围（挂载点）**，严格遵循 §8 默认：
1. 后端 `creative_mcp_servers` 表 + `mcp.py` 模块。
2. MCP 客户端：基于 **FastMCP Client** 做 `tools/list` 挂载点聚合（拉取外部 server 提供的工具清单并缓存）。
3. 角色绑定：复用 `roles.mcp_json`（server_id 列表），与 M2 的 `skills_json` 同构。
4. 端点：`/creative/mcp/servers`（GET/POST/DELETE）+ `/creative/mcp/discover`（POST）+ `/creative/roles/{id}/mcp`（PUT）。
5. 前端：角色编辑器新增「MCP」子页签（多选 + online/offline 状态）；工作台显示 MCP 工具区动态。
6. **真实 `tools/call` 调用后置**（§8 默认）：首版只做「挂载 + 发现 + 角色绑定 + 工具清单注入 system_prompt」，不做业务链路里的实际工具执行。
7. 内置 MCP server **占位/mock**：首版用 1 个本地 mock server 做验收，不接真实外部服务。

**不在首版**：自动发现、真实业务调用、MCP 鉴权深度（仅预留 `auth_json` 字段）、A2A。

---

## 1. 联网调研结论（参考来源 + 借鉴 + 适配）

| 主题 | 调研结论 | 主要参考来源 | 本项目借鉴 / 适配 |
|---|---|---|---|
| **MCP Python 客户端** | `fastmcp.Client` 自动推断传输：`Client(url)`→现代 Streamable-HTTP；`Client({command,args})`→STDIO 子进程；`async with client:` 上下文；`await client.list_tools()` 返回工具清单；`await client.call_tool(name, args)` 结果在 `.data`；多 server 配置自动加前缀聚合；`mode="auto"` 协商现代/legacy，`cache=True` 缓存 list 结果 | FastMCP 官方文档 `gofastmcp.com/clients/client`（v4.0.0 beta 文档，PyPI 活跃维护） | **采用 fastmcp 作 MCP 客户端依赖**（不自己造 transport 轮子）。实现用 `list_tools()` 做挂载点聚合。注意：文档版为 4.0 beta，落地时 `pip index` 确认可装正式版并锁定版本号 |
| **FastAPI ↔ MCP 反向** | `fastapi-mcp`（tadata-org）把现有 FastAPI 端点自动暴露成 MCP 工具（零配置）。方向相反（本应用当 server 而非把自身暴露） | GitHub `tadata-org/fastapi_mcp`、FastAPI-MCP 中文实战 | **仅参考、不引入**：本项目是「消费外部 MCP」，方向相反；避免误加反向依赖 |
| **MCP + Skills 关系** | MCP=系统执行能力（API/DB/工具调用）；Skills=任务能力封装（`SKILL.md`+工具集+工作流）。两者叠加=完整 Agent 能力 | 腾讯云《MCP 与 Agent Skills 关系》（2026-01）、awesome-agent-skills | 印证本项目「角色 = system_prompt + skills + mcp」分层架构正确；MCP 段只注入「可调用工具名+描述」到 system_prompt，与 M2 skills 段同源写法 |
| **协议层定位** | MCP=Agent↔工具；A2A=Agent↔Agent。本项目只关心单 Agent 的 MCP | AI Agent 协议生态全景 2026 | 首版不做 A2A，范围收敛 |

**选型裁决（主流认可度）**：MCP Python 客户端生态 2026 年以 `fastmcp` 为社区主流（官方 SDK 的 client 能力被其吸收并 Pythonic 化），故选 `fastmcp` 而非手搓 `mcp` 官方 SDK 的底层 transport。

---

## 2. 数据模型（DB）

### 2.1 新增表 `creative_mcp_servers`（对齐规划文档 §3 建表草案）
```sql
CREATE TABLE IF NOT EXISTS creative_mcp_servers (
  server_id    TEXT PRIMARY KEY,          -- mcp_<16hex>
  name         TEXT NOT NULL,             -- 显示名（如「剧作知识库」）
  transport    TEXT NOT NULL,             -- 'http' | 'stdio'
  endpoint      TEXT,                     -- http: MCP URL；stdio: 可空（用 command/args）
  command      TEXT,                      -- stdio: 启动命令（如 python）
  args_json    TEXT,                      -- stdio: 命令参数 JSON 数组
  env_json     TEXT,                      -- stdio: 环境变量 JSON（含 API_KEY 等敏感，落库需注意）
  auth_json    TEXT,                      -- http: 鉴权头 JSON（如 {"Authorization":"Bearer xxx"}），首版仅存不强制用
  status       TEXT DEFAULT 'unknown',    -- online | offline | unknown
  tools_json   TEXT,                      -- 该 server 提供的工具清单缓存（discover 后写回）
  note         TEXT,
  created_at   INTEGER,
  updated_at   INTEGER
);
```

### 2.2 角色绑定（复用既有 `roles.mcp_json`）
- `roles` 表已有 `mcp_json TEXT NOT NULL`（规划文档 §3），结构存 `server_id` 列表：`["mcp_xxx","mcp_yyy"]`。
- `roles.py` 的 `create_role`/`update_role` 增加 `mcp` 字段写入 `mcp_json`（与 M2 的 `skills` 字段同构处理）。
- 校验函数 `validate_mcp_ids(conn, ids)`（仿 `validate_skill_ids`）：返回 `(ok, missing)`。

### 2.3 建表/迁移位置
- `server/db.py` 新增 `_ensure_creative_mcp(conn)`，在 `_init_db` 的 `_ensure_creative_skills(conn)` 之后调用（与 M2 同模式）。
- 存量角色 `mcp_json` 默认为 `"[]"`，向后兼容，无需数据迁移。

---

## 3. 后端模块 `server/creative/mcp.py`（新建）

与 `skills.py` 同构（纯逻辑，不碰端点层）：

| 函数 | 职责 |
|---|---|
| `ensure_mcp_tables(conn)` | 建 `creative_mcp_servers` |
| `register_server(conn, data)` | 落库；`server_id=mcp_<16hex>`；同名查重 `raise ValueError("name_dup")` |
| `list_servers(conn)` | 返回全部（含缓存 tools_json、status） |
| `get_server(conn, server_id)` | 单查；无则 `None` |
| `delete_server(conn, server_id)` | 删除；内置标记预留（首版全为用户注册，返回删除行数） |
| `validate_mcp_ids(conn, ids)` | 仿 `validate_skill_ids` → `(ok, missing)` |
| `discover_server(data)` | **核心**：用 `fastmcp.Client` 连接（http/stdio），`await list_tools()`，返回工具清单；连接失败抛 `MCPOffline` 类异常；结果供缓存 |
| `mcp_system_extra(conn, server_ids)` | 拼 `# 角色 MCP 工具` 段（server 名 + 各工具 name/desc），注入角色 system_prompt，与 M2 `skills_system_extra` 同源写法 |

**discover 实现要点（FastMCP Client）**：
```python
from fastmcp import Client

async def discover_server(data):
    if data["transport"] == "http":
        client = Client(data["endpoint"])
    else:  # stdio
        client = Client({"mcpServers": {"s": {"command": data["command"],
                                              "args": data.get("args") or [],
                                              "env": data.get("env") or {}}}})
    async with client:
        tools = await client.list_tools()      # 返回 Tool 对象列表
    return [{"name": t.name, "description": t.description,
             "schema": t.inputSchema} for t in tools]
```
- 连接失败（超时/拒绝/握手失败）→ 捕获并抛结构化异常，由端点层转 `ApiError("MCP_OFFLINE", ...)`，**禁止静默吞**（CLOSE-02 红线）。
- 超时：`REDUN` 红线要求外部调用显式超时；FastMCP Client 支持 `timeout=` 参数，discover 设 30s（与平台 HTTP 超时一致）。

---

## 4. 端点（遵守 `routers.py` 外观红线：`@api.post` 增量追加）

全部加在 `server/_creative_extras.py` 的 `register(api)` 内（与 M2 同位置），**不新建 `server/creative/` 子包以外的端点文件**（规划文档 §9 对齐）。

| 方法 + 路径 | 入参 | 行为 | 错误码（须登记 `ERROR_CODES`） |
|---|---|---|---|
| `GET /creative/mcp/servers` | — | `CS.list_servers(conn)` | — |
| `POST /creative/mcp/servers` | `{name, transport, endpoint?, command?, args?, env?, auth?}` | `register_server`；catch `ValueError("name_dup")`→`SKILL_NAME_DUP` 复用或新增 `MCP_NAME_DUP` | `MCP_NAME_DUP`(20042) / `MCP_REGISTER_INVALID`(20043) |
| `DELETE /creative/mcp/servers/{id}` | — | `get_server` 无→`MCP_NOT_FOUND`；否则 `delete_server` | `MCP_NOT_FOUND`(40420) |
| `POST /creative/mcp/discover` | `{transport, endpoint?, command?, args?, env?}`（不持久化，仅探活+返回工具） | `discover_server`；成功返回 `tools` + `status:"online"`；失败→`MCP_OFFLINE` | `MCP_OFFLINE`(20044) / `MCP_REGISTER_INVALID` |
| `PUT /creative/roles/{id}/mcp` | `{mcp: [server_id,...]}` | `validate_mcp_ids` 校验 → `CR.update_role(conn, id, {"mcp": ids})` | `MCP_ID_INVALID`(20045) / `ROLE_NOT_FOUND`（M2 已登记） |

> 复用 M2 已登记的 `ROLE_NOT_FOUND`。新增 5 个 MCP 错误码须写入 `server/common.py ERROR_CODES`（**APIERROR 红线**：name 未登记会静默 500）。

---

## 5. 前端（Vue3，改 `src/` 后 `npm run build`）

### 5.1 角色编辑器 `RoleEditorModal.vue`（仿 M2 Skills 子页签）
- `form` 加 `mcp: []`；新增 `allMcp` ref。
- `watch(visible)` 内 `API.creativeMcpList()` 填充 `allMcp`（同 M2 `creativeSkillsList` 模式）。
- 新增「**MCP**」子页签（与 Skills 并列），内渲 `.mcp-grid` 卡片：`v-for="m in allMcp"`，`:class="{on: form.mcp.includes(m.server_id)}"`，`@click="toggleMcp(m.server_id)"`。
- 每张卡片显示：名称 + 状态徽标（`online` 绿 / `offline` 红 / `unknown` 灰，读 `m.status`）+ 工具数（`len(m.tools_json)`）+ 「该 server 提供的工具」列表。
- `save` / `runPreview` 后调 `API.creativeRoleSetMcp(id, {mcp: form.mcp})`（仿 `creativeRoleSetSkills`）。

### 5.2 工作台 `Workbench.vue`（动态工具区）
- 角色系统区新增 `mcpRegistry` ref + `currentMcp` computed（按 `activeRoleId` 找角色 `mcp_json` 映射 registry，同 M2 `currentSkills` 模式）。
- 顶部 `.wb-top` 在 Skills chips 旁追加 MCP 区：`<span class="ro-mcp" v-if="currentMcp.length">…</span>`，每 server 一个圆角 chip（蓝/灰按 status）。
- **切角色 → MCP 区随之变化**（与 Skills 共用「切换即刷新」逻辑，复用 `loadSkills` 扩展为 `loadCapabilities`）。
- **MCP 调用日志面板**（规划文档 §3 M3 前端项）：首版因真实调用后置，先做「预留面板」——显示已挂载 server + 工具数 + 「调用（未启用）」占位；真实 call 接入时在面板落日志（与 LLM token 一起聚合，复用 `creative_records` token 字段）。

### 5.3 新增 API（`src/api.js`）
```js
creativeMcpList   = () => get('/creative/mcp/servers')
creativeMcpCreate = (b) => post('/creative/mcp/servers', b)
creativeMcpDelete = (id) => del('/creative/mcp/servers/'+id)
creativeMcpDiscover = (b) => post('/creative/mcp/discover', b)
creativeRoleSetMcp   = (id,b) => put('/creative/roles/'+id+'/mcp', b)
```

---

## 6. 验收脚本清单（机器判定：断言 + 非零退出，禁止人工读日志）

### 6.1 后端 pytest（零模型调用）`server/tests/test_creative_mcp.py`
| 用例 | 断言 |
|---|---|
| `test_register_and_list` | POST 注册 → GET 列表含该 server；同名 `register_server` 抛 `ValueError("name_dup")` |
| `test_delete_server` | 删用户 server 返回 1；删不存在 → `MCP_NOT_FOUND` |
| `test_validate_mcp_ids` | 合法 ids → `(True, [])`；含非法 → `(False, [缺失id])` |
| `test_discover_mock_stdio` | 起本地 mock MCP server（stdio，见 §6.3）→ `discover_server` 返回其工具清单；断连 URL → 抛离线异常 |
| `test_role_bind_mcp_and_prompt` | `CR.create_role` 带 `mcp:[id]` → `get_role` 回读 `mcp_json`；`build_role_system_prompt(role, conn)` 含 `# 角色 MCP 工具` 段与工具名 |

### 6.2 前端 Playwright E2E `tests/verify_creative_mcp.mjs`（零模型，BASE=:8099）
| 步骤 | 断言（预期结果） |
|---|---|
| [1] 进 `/creative` | 无报错遮罩（复用 M2 的 `.cd-mask` 清理逻辑） |
| [2] 开角色编辑器 → MCP 子页签 | 显示 ≥1 个 MCP server 卡片（先手动注册 1 个 mock） |
| [3] 注册 mock MCP server | 经 `creativeMcpCreate` 注册（transport=stdio 指向 mock 脚本）；列表出现且 status 可探 |
| [4] 勾选该 server 卡片 | `.mcp-grid .mcp-card.on` 高亮 |
| [5] 保存角色 | 顶部 `.ro-mcp` 出现该 server chip |
| [6] 切「剧本编剧」（无 mcp）→ chip 消失 | 动态变化 PASS |
| [7] 切回「画面企划官」→ chip 重现 | 动态变化 PASS |
| [8] 清理 | `creativeRoleSetMcp` 还原为空 + `creativeMcpDelete` 删 mock server，库干净 |

### 6.3 Mock MCP server（验收用，不进生产）
- 新建 `server/tests/mock_mcp_server.py`：用 `fastmcp` 起一个内存/本地 server，暴露 1–2 个工具（如 `echo_tool(input)→input`），供 pytest/Playwright 真实连接验证 `list_tools` 挂载路径。
- Playwright 注册时用 `transport="stdio"` + `command="<venv>/python"` + `args=[mock_mcp_server.py 路径]`，走与真实外部 server 完全相同的发现链路（不造假）。

---

## 7. 待拍板 §8 事项（写码前必须你确认）

| # | 事项 | 本方案默认建议 | 影响 |
|---|---|---|---|
| 1 | 传输优先级：首版主推 **HTTP(Streamable)** 还是 **STDIO**？ | 两者都支持；验收 mock 用 **STDIO**（最易本地起）；HTTP 预留 URL 字段 | mock 实现方式 |
| 2 | 真实 `tools/call` 是否首版就接？ | **后置**（§8 默认）。首版只挂载+发现+注入 system_prompt | 工作量 +1–2 天；若你要首版即真调用，我会在 §5.2 日志面板接真实调用 |
| 3 | 鉴权（`auth_json` api key header）首版是否启用？ | 字段预留、不强制使用 | 安全；真实外部 server 接入时再细做 |
| 4 | MCP server 注册：手动（mock）还是自动发现？ | **手动**（§8 默认）+ mock 验收 | M3 工作量 |
| 5 | mock server 是否随仓库提交（方便复跑验收）？ | 是，`server/tests/mock_mcp_server.py` 入库 | 验收可重复 |

**请确认**：以上默认项是否采纳？尤其 #2（真实调用是否首版接）直接决定工作量与 §5.2 实现深度。

---

## 8. 风险与红线（落地时必守）

1. **`ERROR_CODES` 登记红线**：5 个新 MCP 错误码必须写入 `server/common.py`，否则静默 500（M2 已踩过此坑，已加回归 `test_creative_extras.py::test_task8_error_names_all_registered_in_error_codes` 白盒扫描，新增 name 会自动被发现）。
2. **`ApiError` 信封红线**：错误一律 `raise ApiError(name, detail)`，禁止 `return ok({"error":...}, code=xxx)`（HTTP 状态码必须 == envelope.code）。
3. **CLOSE-02 禁止静默吞**：discover 连接失败必须显式抛 `MCP_OFFLINE`，前端 `useConfirm().alertError` 提示（ElMessageBox 在 build 后不渲染，铁律）。
4. **REDUN 外部超时**：discover 设 30s 显式超时；STDIO 子进程启停用 try/finally 释放（OPS-01）。
5. **重启链路**：改后端必须 `kill 7788` + 清 `__pycache__` + `Start-Process` 重启，且显式 `$env:MANJU_DB_PATH="d:\AI\manju_agent\server\_work_snapshot.db"`（活跃库，见 memory 66399302）。改前端 `npm run build`（8099 静态自动更新，测试加 `ignoreHTTPCache`）。
6. **依赖新增**：`requirements.txt` 追加 `fastmcp`（锁定可装版本）；`server/.venv` 需 `pip install fastmcp`。落地前先 `pip index versions fastmcp` 确认版本，避免 4.0 beta 陷阱。
7. **单一来源**：同名查重、`validate_mcp_ids`、`mcp_system_extra` 放 `mcp.py` 函数内，端点层不重复校验（M2 已确立此原则）。
8. **敏感信息**：`env_json`/`auth_json` 含 API_KEY，日志须脱敏（LOG-04 红线），禁止原样落日志。

---

## 9. 落地顺序（审完确认后执行）

1. `db.py` 加 `_ensure_creative_mcp` + `_init_db` 调用；`common.py` 加 5 错误码。
2. `creative/mcp.py` 模块（建表/CRUD/discover/validate/system_extra）。
3. `roles.py` 加 `mcp` 字段处理 + `build_role_system_prompt` 拼 MCP 段。
4. `_creative_extras.py` 加 5 端点 + `api.js` 加 5 方法。
5. `RoleEditorModal.vue` MCP 子页签 + `Workbench.vue` MCP 动态区。
6. `server/tests/mock_mcp_server.py` + `test_creative_mcp.py`（pytest）。
7. `tests/verify_creative_mcp.mjs`（Playwright）。
8. 重启 7788（MANJU_DB_PATH）+ `npm run build` + 跑 pytest + Playwright，输出 `MCP_VERIFY_OK`。
