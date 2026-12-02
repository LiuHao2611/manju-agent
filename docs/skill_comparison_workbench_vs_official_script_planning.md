# 技能全量对比分析：工作台侧「剧本创作实际触发的技能」 vs 自由画布「剧本策划助手」

- **日期**：2026-09-28
- **取证方式**：只读。未调用任何模型（红线）。所有数字来自真实库 `server/_work_snapshot.db` 与源码实跑导出。
- **对比对象 A（工作台侧）**：会话 `cs_5917e8fab1704179`「成小玉成年后现代都市」（创建 2026-09-28 10:48:20，最后更新 10:51:04，状态「已完成」）实际触发的技能链。
- **对比对象 B（自由画布侧）**：updream 官方技能 `script-planning-optimizer-i2`（中文名「剧本策划助手」），协议真值源 `official_canvas/docs/official_skill_protocol.md` + `official_script_chat_protocol.md` + `official_hist_messages_20260924.json`。
- **纪律约束**：`official_canvas/` 与官方包对 AI **只读**（FS-04），本次未修改任何官方文件。

---

## 一、工作台侧：刚才那次剧本创作「实际触发」了什么

### 1.1 会话实证

| 项 | 值 |
|---|---|
| session_id | `cs_5917e8fab1704179` |
| 标题 | 成小玉成年后现代都市 |
| mode / scope | 主题 / script（剧本） |
| role_id | `cr_builtin_writer`（剧本编剧 📝） |
| 模型 | `deepseek-v4-pro-ga-260813` |
| 记录分布 | 用户 1 · 思考 4 · 工具 8 · 输出 1 · 决策 2 |
| 总耗时 / token | 输出记录 78.8s，in 5221 / out 4380 |

**关键事实：`creative_sessions.activated_skills` 为 `NULL`。**
即：本次创作**没有走任何「会话级激活」通道**，全部由**角色静态绑定**驱动。这一点决定了后面所有差异的根源。

### 1.2 实际绑定的技能（角色 skills_json）

```
cr_builtin_writer → skills_json =
["builtin-split", "builtin-twist", "builtin-pacing", "builtin-missing", "builtin-dict"]
          场景拆分        反转建议        节奏分析        缺词审核        词库检索
```

技能表 `creative_skills` 中这 5 个的 `builtin=1`，工具绑定情况：

| skill_id | 名称 | tools_json | system_extra 长度 |
|---|---|---|---|
| `builtin-split` | 场景拆分 | `[]` | 72 |
| `builtin-twist` | 反转建议 | `[]` | 67 |
| `builtin-pacing` | 节奏分析 | `[]` | 67 |
| `builtin-missing` | 缺词审核 | `[]` | 69 |
| `builtin-dict` | 词库检索 | `["search_dictionary"]` | 78 |

> ⚠️ **5 个技能里只有 1 个带可执行工具入口，另外 4 个是纯自然语言提示词片段。**

### 1.3 实际注入的 system prompt（源码实跑导出）

> 诚实声明：线上未把实际发出的 system prompt 落库，以下为**按代码路径实跑导出**（`build_role_system_prompt`
> + `skills_system_extra` 真跑一遍）的结果，字符数与字段均为实测值，但**不是线上抓包**。

链路：`agent.build_system_prompt(role_id, activated_skill_ids=None)`
→ `roles.build_role_system_prompt(role, conn)` → `skills.skills_system_extra(conn, role.skills_json)`
→ `+ _output_contract("script")`

实跑产物（`build_role_system_prompt` _len 1355 字符 + 技能段 926 字符 + 输出契约 921 字符）：

```
# 角色 / # 职责                        ← role.system_prompt
# 工作准则 x4                          ← role.rules_json
# 可调用的工具                          ← role.tools_json = search_dictionary
# 可用技能（以下能力已就绪，请依据各自「触发条件」判断是否调用…）
- **场景拆分**（builtin-split）：…当用户给出一个故事主题或大纲、需要拆成可逐场创作的场景时使用。
- **反转建议**（builtin-twist）：…
- **节奏分析**（builtin-pacing）：…
- **缺词审核**（builtin-missing）：…
- **词库检索**（builtin-dict）：…
# 技能执行说明
- 场景拆分：你可以使用「场景拆分」能力：…
- 反转建议：…
- 节奏分析：…
- 缺词审核：…
- 词库检索：…
# 角色 MCP 工具                        ← role.mcp_json
- 创意工具箱：word_count / echo_tool
【作答方式：…在最后附一个 ```json 代码块…】 ← _output_contract(script)
```

**语义**：技能以「能力清单 + 触发条件描述」的形式**无条件常驻**在每一轮 system prompt 里，由模型自行判断何时用。

### 1.4 真实调用轨迹（8 条工具记录，全部同一个工具）

```
query=雨夜   → hit, 城市夜景/city night  (hit_score 20.7)
query=霓虹   → hit, 霓虹光/neon lighting (117.3)
query=逆光   → hit, backlight           (138.0)
query=胶片   → hit, 胶片颗粒/film grain (117.3)
query=白衬衫 → hit, white shirt         (138.0)
query=旗袍   → hit, cheongsam           (138.0)
query=盘扣   → hit, 盘扣外套            (85.0)
query=浅景深 → hit, shallow depth of field (138.0)
```

**推论**：
- 8 次工具调用 100% 属于 `builtin-dict`（唯一带 tool 的技能）→ **「场景拆分 / 反转建议 / 节奏分析 / 缺词审核」在那一轮没有任何可执行痕迹**。
- 检索的 8 个词里 **5 个是画面词**（霓虹/逆光/胶片/白衬衫/浅景深），由 **script 角色**去检索画面词库 → 跨 scope 复用已发生，但**没有技能边界约束**。
- 最终输出 content 含 `logline / beats[起承转合] / scenes[] / characters[] / used_tags / missing_tags`，与 `_output_contract(script)` 的 JSON 字段**逐一对齐** → 输出契约是硬约束，技能是软约束。

---

## 二、自由画布侧：「剧本策划助手」技能契约

### 2.1 技能元数据（launch-spec 抓包真值）

```jsonc
{
  "plugin_id": …, "skill_dir": "script-planning-optimizer-i2", "version": 1,
  "name": "剧本策划助手", "source": "personal", "author": "updream官方",
  "input_types": ["document"],            // ← 输入契约：项目文档
  "output_types": ["text"],               // ← 输出契约：纯文本
  "agent_mode": "single_agent", "agent_count": 1,
  "agent_opening_prompt": "先判断输入是已有故事还是初步想法。执行三维诊断分析世界观、人物与冲突，
     建立包含不可改核心的控制层。在用户确认修改路线后，严禁直接跳过结构设计，
     须依次输出诊断报告、深化大纲及剧本正文，并根据需要同步至画布或项目资产。",
  "output_artifacts": [                    // ← 4 个产物，竖排落在画布 x:760
    {"key":"diagnostic_report",    "name":"剧本诊断报告",  "y":36,  "type":"text"},
    {"key":"story_outline",        "name":"深化故事大纲",  "y":112, "type":"text"},
    {"key":"script_content",       "name":"剧本正文/改写", "y":188, "type":"text"},
    {"key":"character_world_file", "name":"人物与世界观设定","y":264,"type":"text"}
  ],
  "input_topology": { "nodes":[agent_main, input_document_2], "edges":[document→agent] },
  "permission_state": "available", "manifest_status": "valid",
  "recommended_models": {"video": "sed2"}, "agent_node_id": 34653537
}
```

### 2.2 技能发现与激活链（9 步，实测 URL 全链）

```
1. GET  /api/skills/community?sort=hot&page=1&page_size=12   → 技能市场（total=161）
2. GET  /api/skills/my-activations                            → 我的技能
3. GET  /agent/skills/projects/{pid}/disabled                 → 项目禁用技能
4. POST /api/skills/plugin/{dir}/launch-spec                  → 启动规格（body 需 project_id 为字符串，int 会 422）
5. POST /api/skills/plugin/{dir}/bind-agent-node              → 绑定画布 Agent 节点
6. POST /agent/v2/conversations/{src_cid}/fork-turn           → fork 技能会话
7. POST /agent/v2/conversations/{cid}/seed-messages           → 种子消息注入
8. GET  /api/skills/community/{dir}                           → 技能详情
9. GET  /api/skills/community/{dir}/examples/default          → 默认示例（画布快照）
```

### 2.3 触发语义（与工作台最大的不同）：`/skill` 斜杠 + fork_marker 一次性

用户消息体为 `/script-planning-optimizer-i2`，服务端回一条特殊消息：

> `message_type: "fork_marker"`
> 「用户上一轮对话激活了 剧本策划助手 这个 skill，画布里的节点 id 为 34653537。该 skill 已经 fork 到画布 Agent 节点执行，右侧主 Agent 没有这轮 skill 的 assistant 结果…**只有用户再次以 /skill 显式开头时，才允许加载 skill**。」

→ **技能 = 一次性 fork 到独立 Agent 节点**，不常驻主对话上下文，需要重新点名才能再次加载。

### 2.4 运行轨迹（with-agent 实测）

```
user      | 根据项目里的剧本，先做剧本诊断报告：…
thinking  | 🤔 正在分析您的请求...
thinking  | 我先读项目里的剧本，再做诊断报告。
thinking  | 🔧 正在执行 asset_folder...        ← 工具：读项目资产
message   | ❌ 错误: on_tool_result() takes from 2 to 3 positional arguments but 4 were given
                                              ← 官方后端 bug，本次运行失败并降级
SSE 事件序：trace_context → thinking_reset → progress(analyzing) →
            [progress(tool_error)] → text_delta×N → result → task_complete → [quick_actions]
```

普通对话场景工具为 `skill_read`（读项目文档），技能场景为 `asset_folder`。

### 2.5 附带能力（工作台目前没有的）

| 能力 | 端点 |
|---|---|
| 项目级技能禁用 / 预算 | `/agent/skills/projects/{pid}/disabled` (+ skill_budget) |
| 技能市场激活 | `/api/skills/plaza/{sid}/activate` (DELETE 取消) |
| 技能编辑台 | `/agent/skill-studio/session/start` · `/agent/skill-studio/edit` |
| 技能测试会话 | `/agent/skills/test-conversation` |
| 测试配额 | `/agent/skills/test-quota`（image/video remaining） |
| 测试运行停 | `/agent/skills/test-run/stop` |
| 提示词优化 | `/agent/v2/conversations/{cid}/confirm/{cap}/prompt-optimize` |
| 追问快捷动作 | SSE 末事件 `quick_actions[]`（「继续写场4B教导处交锋」） |

---

## 三、全量逐维度对比

| # | 维度 | 工作台（本次剧本创作） | 自由画布「剧本策划助手」 | 判读 |
|---|---|---|---|---|
| 1 | 技能定义载体 | `creative_skills` 表：`name/desc/system_extra/tools_json/scopes_json/bundle_path`；支持 bundle zip 导入导出 | 官方插件包 `plugin.*`：`agent_opening_prompt / input_types / output_types / output_artifacts / input_topology` | 官方是**结构化契约**，工作台是**自然语言段** |
| 2 | 技能发现 | `GET /creative/skills`（本地技能库）+ `SkillMarketDrawer` 抽屉 | `/api/skills/community` 广场，total=161 全局市场 | 官方有**真实社区规模**，工作台是本地库（红文档已注明） |
| 3 | 触发方式 | ①角色静态绑定（自动）②会话激活抽屉点选 | 用户 `/skill` 斜杠显式点名 | **官方显式、工作台隐式** |
| 4 | 生命周期 | 会话级常驻（`activated_skills` 叠加角色 `skills_json`，每轮都注入） | **一次性**：fork 到 Agent 节点，需再次 `/skill` 才重载 | 官方更省 token、无能力污染 |
| 5 | 注入位置 | 全部塞进同一个 system prompt | `agent_opening_prompt` 作为独立 Agent 的系统提示词，跑在**独立会话** | 官方上下文隔离更干净 |
| 6 | 能力边界声明 | `desc` 里有「当用户…时使用」触发式描述（对齐 Agent Skills 规范） | `input_types/output_types/output_artifacts` + `input_topology` 图结构 | 官方边界是**机器可校验**的 |
| 7 | 输入契约 | 无显式契约；`_output_contract(scope)` 只约束**输出** | `input_types:["document"]`，`input_document_2` → `agent_main` 一条边 | 官方输入输出都有 |
| 8 | 输出契约 | `_output_contract("script")`：先自然语言讲，**最后附 ```json 代码块**（logline/beats/scenes/characters/used_tags/missing_tags） | 4 个 `output_artifacts` 文本节点竖排落画布（x:760，y=36/112/188/264） | 工作台是**一段 JSON 混在正文里**；官方是**结构化多产物** |
| 9 | 工具调用 | `search_dictionary`（仅 `builtin-dict` 有）；实测 8 次、耗时 0–51ms、命中率 100% | `asset_folder`（技能场景）/ `skill_read`（普通对话） | 官方工具链路有 bug，工作台本地工具健康 |
| 10 | 工具失败降级 | 无显式记录；词库查不到走 `missing_tags`（禁止编造） | `progress(tool_error)`「操作未成功，正在为您调整方案后重试」→ 降级纯文本 | 官方有**可见降级提示**，工作台降级在 JSON 字段里 |
| 11 | 结果落点 | 成品卡（`creative_outputs`）+ 双写 `{oid}.md`/`{oid}.json` | 画布 Agent 节点 + 4 个 text artifact 节点（可在画布上排布/连线） | 官方结果**可编排进画布**，工作台是线性卡片 |
| 12 | 可观测性 | records 有 用户/思考/工具/输出/决策 5 类；**没有「技能」类记录** | thinking 步数徽标「已完成 (N步)」+ fork_marker + quick_actions | 官方能看出「跑了什么」，工作台**看不出哪个技能生效** |
| 13 | 持久化 | `creative_skills` / `creative_sessions.activated_skills` / `creative_roles.skills_json` 三处 | 插件包 + Agent 节点 / fork 会话 | 工作台**三处分散**，官方单一 plugin 元数据 |
| 14 | 项目级禁用 | **无**（只有角色级 + 会话级） | `/agent/skills/projects/{pid}/disabled` + `skill_budget` | ⚠️ 工作台缺这块 |
| 15 | 技能创作 | bundle zip 导入/导出（`create_skill/save_skill_bundle/export_skill_bundle_zip`） | Skill Studio 可视化编辑 | 官方更强 |
| 16 | 技能测试 | 无 | test-conversation / test-quota / test-run/stop | ⚠️ 工作台缺测试台 |
| 17 | 提示词优化 | 无 | `prompt-optimize`（确认卡内） | 官方有，工作台无 |
| 18 | 追问引导 | 无 | `quick_actions[]`（可点即发） | ⚠️ 工作台缺 |
| 19 | 溯源 trace | ❌ 无 trace_id；只有 model/duration_ms/in_tokens/out_tokens/hit_rate | SSE 首事件 `trace_context`：`root_trace_id / run_segment_id / conversation_turn_id / request_message_id` | ⚠️ 违反 LOG-01 |
| 20 | 模型绑定 | 会话级模型下拉（`srow` 读 model），非技能绑定 | `recommended_models:{video:"sed2"}` 建议模型 | 官方技能**自带推荐模型** |
| 21 | 计费透明 | ✅ in/out/cache_hit_tokens + hit_rate 全记 | 文本模型免费（不耗积分），但不记 token | 工作台更透明 |
| 22 | 画布联动 | ❌ 无画布节点概念 | ✅ skill 输出直接落成画布节点，可连线 | ⚠️ 工作台与画布割裂 |

---

## 四、三条最值得注意的结论

**1. 工作台的「技能」一半是提示词，不是可执行的技能。**
`builtin-split / builtin-twist / builtin-pacing / builtin-missing` 的 `tools_json` 都是 `[]`——它们只是被拼进 system prompt 的一段自然语言。模型「用了」它们，只能体现在正文措辞里，**没有工具调用记录、没有中断点、没有重试、没有产物**。这次剧本创作 8 次工具调用 100% 属于 `builtin-dict`，其余 4 个技能**零可执行痕迹**。

**2. 「常驻注入」是这套设计最贵的一笔账。**
角色绑定的 5 个技能，每轮 system prompt 固定多出 **926 字符清单 + 5 条执行说明**；加上 `presetLocked` 后只能在会话内增、不能在会话内减。模型面对 5 段「当用户…时使用」的触发描述，判断力会被摊薄——它可能为一句「节奏」就跑一遍节奏分析，也可能整轮把节奏分析忘干净。

**3. 自由画布真正的护城河不是「技能数多」，而是「技能有产物」。**
`output_artifacts` 让诊断报告 / 故事大纲 / 剧本正文 / 人物设定变成画布上**可定位、可连线、可复查的节点**。工作台的成品目前是「一段 JSON 藏在聊天正文末尾」，下游（送文生图 / 存配方 / MD 查看）只能整体取用，没法按需抽取其中一份产物。

---

## 五、补齐建议（按优先级，需用户确认后再动手）

| 优先级 | 建议 | 理由 | 落地形态（增量 / 旁路） |
|---|---|---|---|
| **P0** | 给工作台补「技能触发」可观测性：模型输出里出现技能特征时，落一条 `record_type=技能` 记录（技能名 + 命中位置），并在步骤条里显示 | 现在**无法机器判定**「哪个技能真的生效了」，与 DONE-01「验证」项直接冲突 | 在 `records` 加类型或在 `creative_nodes` 加 `skill_id` 字段；`_parse_output` 处旁路判定，不改现有 5 类记录行为 |
| **P0** | 把 `/skill` 斜杠触发 + fork_marker 一次性语义补上（现在只能点抽屉，且会话级常驻） | 与官方对齐最直观的一处；也解决「常驻注入」的 token 浪费 | 新端点旁路（不改 `/start` 现有注入），前端输入框首字符 `/` 时解析 |
| **P1** | 技能级产物：`builtin-split` 等技能允许产出结构化片段（场景列表/反转点/节奏评估），落到成品卡或节点 | 对齐 `output_artifacts`，让技能结果可抽取、可复用 | `skills.py` 加可选 `output_schema`，`_finish` 旁路写入成品，不动现有双写 |
| **P1** | 项目级技能禁用 + 预算（对齐 `skill_budget`） | 当前项目无法关掉某个技能，只有改角色一条路 | 新表/新列，端点旁路 |
| **P1** | `quick_actions` 追问引导 | 官方实测能显著降低「继续写下一场」的断点 | 成品卡下方按钮，读 `out.quick_actions` |
| **P2** | trace_id 贯穿（LOG-01） | SSE/日志现在无 trace 串 | `creative_records` 加 `trace_id` 列 |
| **P2** | 技能测试台（test-conversation / quota / stop 同构） | 技能改完没法零风险试跑 | 新端点，旁路 |
| **P2** | `prompt-optimize` | 确认卡里优化提示词 | 新端点 |

> **红线提醒**：以上任何一项落地都必须遵守无创性原则——不得改动 `cr_builtin_writer` 现有 system_prompt 内容、不得改 `_output_contract(script)` 现有字段、不得破坏 `presetLocked` 与成品双写。

---

## 附：取证命令（可复跑，只读）

```bash
# 1. 会话与角色绑定
python -c "import sqlite3;c=sqlite3.connect('file:D:/AI/manju_agent/server/_work_snapshot.db?mode=ro',uri=True);print(c.execute(\"select skills_json from creative_roles where role_id='cr_builtin_writer'\").fetchone())"

# 2. 会话实际激活技能（本例为 NULL）
python -c "import sqlite3;c=sqlite3.connect('file:D:/AI/manju_agent/server/_work_snapshot.db?mode=ro',uri=True);print(c.execute(\"select activated_skills from creative_sessions where session_id='cs_5917e8fab1704179'\").fetchone())"

# 3. 实际注入的 system prompt（不调模型）
cd D:/AI/manju_agent/server && MANJU_DB_PATH=D:/AI/manju_agent/server/_work_snapshot.db python -c "
import sys;sys.path.insert(0,'.')
from db import get_conn
from creative import roles as R, skills as CS
c=get_conn(); role=R.get_role(c,'cr_builtin_writer'); print(CS.skills_system_extra(c, role['skills_json'])); c.close()"
```
