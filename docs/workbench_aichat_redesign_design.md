# 创作工作台对话前后端 · 按自由画布 aichat 范式重构 · 设计稿

> 状态：已实现（Phase 1–4 落地 + 重启 7788 验证通过 · 2026-09-28）
> 日期：2026-09-28
> 依据：官方画布协议 `official_canvas/docs/official_agent_protocol_full.md` + 前端源码 `assets/{AiChat-*,agentV2Store-*,CanvasPage-*}.js` 实测 + 工作台现状 `src/components/creative/Workbench.vue`(3801) + `server/creative/*` + `server/_creative_extras.py`。

---

## 0. 业务影响评估（三问 · 强制前置）

- **① 能否消费前阶段业务产出？** 创意工坊是独立「会话库」，不消费 P1 资产流水线（导入→扩写→九域→提取→资产运营→参考图）的产出；本次仅重构 `/creative` 内的对话展示，不新增对 P1 的依赖。**不消费、不阻塞。**
- **② 产出能否服务下一阶段？** 工作台成品（画面/剧本/分镜卡）现有下游为「送文生图 / 存配方」。本次「存为文件」为**新增出口且双写**（保留原 `creative_outputs` JSON 列），下游不受影响。
- **③ 是否破坏五阶段流水线闭环？** 创意工坊**不在** PROJECT_MAP §1.5 成功可用线内；本次改动仅限 `/creative/*` 端点内增量 + 前端 `Workbench.vue`，不碰 `ai_local/routers/db` 主链路、不碰 ComfyUI（FS-04）。**不破坏。**

**无创性原则**：4 项特性全部以「新增 / 旁路 / 双写」落地，不回退/改写既有已验收行为（含中栏思考流↔右栏节点流对调布局、预设锁定语义、技能 chips 现状）。

---

## 1. 自由画布 aichat/agent 范式（参考真值）

| 维度 | 自由画布 aichat | 工作台现状 |
|---|---|---|
| 传输 | HTTP SSE `/agent/v2/conversations/{id}/messages/stream` | WS `creative:{session_id}` 推送 |
| 事件序列 | `trace_context→thinking_reset→progress→text_delta×N→result→task_complete→quick_actions` | `node_update/record_append/tool_result/output_ready/session_done` |
| **多阶段展示** | thinking+progress 归组为「已完成 (N步)」徽标；`isFailedStep` 过滤失败步；`mergeRepeatedSteps` 合并连续相同步（源码 `prepareThinkingSteps`） | 右栏已逐节点流；中栏思考流无「N步」归组徽标、失败步未显式过滤、连续同类型未合并 |
| **确认弹窗** | `confirm` 卡：模型/比例/分辨率/提示词 + 取消/添加草稿节点/确认 → 后端建画布节点 + 写执行流 + subscribe 推 `canvas_updated` | 无确认弹窗；直接跑，预设锁定后才允许 |
| **结果存文件** | 图片生成 `POST /api/ai/generate-image/async` → 轮询 `GET /api/ai/task/{id}` → 节点 `cover_url` 更新；`file_entity_id` 落库 | 成品存 `creative_outputs` JSON 列；「送文生图/下载JSON」无 file_entity 概念 |
| **技能加载** | 技能市场 community → launch-spec → bind-agent-node → fork-turn → seed-messages；会话内激活 `activated_skill`，消息头显示技能徽标；技能输出按 `output_artifacts` 落节点 | 技能**静态绑定角色** `skills_json`，`build_role_system_prompt` 已注入 `system_extra`；无会话内市场/激活/运行态徽标 |
| 生成面板 | 结构化卡片（模型/分辨率/比例逐行）+ 免责声明 + 👍👎 + 底部「技能插件·技能社区」+ @引用素材 + 模式选择器 | 底部输入栏已有上下文圈/设置/＋技能/开始创作 |

---

## 2. 取长补短映射（4 目标特性）

### 2.1 生成中多个阶段展示（对标「N步」徽标）
- **新增纯函数** `prepareThinkingSteps(records)`（移植 free canvas 逻辑）：入参 = 本轮的 `REC_THINK/REC_TOOL/REC_HIT/REC_MISS/REC_DECISION` 记录 + 进度语义；产出 = 归组步骤数组（每步带 status:running/done/failed、label）。
  - `isFailedStep`：工具结果失败 / `tool_error` → 标记 failed，UI 置灰/标红并过滤出计数。
  - `mergeRepeatedSteps`：连续相同 label 的步骤合并为「label ×N」。
- **中栏每轮思考块顶部**加「✅ 已完成 (N步)」徽标（N = 有效步数，失败时显示「⚠ 有 N 步未完成」）。
- **后端**：WS `record_append` 已是逐条推送，仅需给 `REC_TOOL` 记录补 `status` 字段（成功/失败）以便前端过滤；不改动事件类型。
- **无创**：右栏 `.wb-nodes` 节点流保持不变，仅在中栏叠加徽标。

### 2.2 创作确认弹窗（对标 confirm 卡）
- **新增 `CreativeConfirmModal`**（仿 free canvas confirm 卡）：展示 角色 / 模式 / 模型 / 预计阶段链（主题→意图→词库→提示词→出图）/ 提示词预览 + 「取消 / 存为草稿 / 确认」。
- 点击「确认」才调用现有 `/creative/session/{id}/start`（参数已齐：mode/text/image_url/model/role_id），**后端零改动**。
- 「存为草稿」= 现有会话草稿态（不调 /start）。
- 仅在**首次启动**（状态=草稿）弹；追问轮（`/refine`）不弹（与 free canvas 一致：确认卡仅首次建节点）。

### 2.3 生成结果存为文件（对标 file_entity）
- **后端旁路双写**：`agent._finish` 落 `creative_outputs` 时，同步把成品 JSON **原子写盘** `outputs/workbench/{session_id}/{output_id}.json`（`.part` 临时文件 + `os.replace`，异常清理半截文件，OPS-01）；`out` 现含 `file_entity_id` / `file_path`，随节点 `content_snapshot` 自动下发前端。**（cover.webp 缩略图本轮未做，后续可补。）**
- **新增轻量端点**（遵守 routers 门面）：`GET /creative/session/{id}/output/{oid}/file` —— 文件不存在 → `ApiError("NOT_FOUND")`（已在 `common.ERROR_CODES` 登记，不回落 500）；存在 → `JSONResponse` 回传全文（attachment 下载）。
- **前端成品卡**加「📄 文件 · {id}」徽标 + 「📄 下载文件」按钮（`downloadFileEntity` 调 `creativeSessionOutputFile`）；保留原「下载JSON/复制英文/送文生图/存配方」动作。
- **无创**：原 `creative_outputs` JSON 列保留（双写），不破坏「送文生图/存配方」下游。

### 2.4 技能加载（对标技能市场 + 运行态徽标）
- **新增 `SkillMarketDrawer`**（仿 free canvas 技能社区）：浏览 `/creative/skills` 列表 + 按角色 scope 过滤 + 一键「本会话激活」。
- **本会话激活**（旁路，不动角色 `skills_json`）：新增 `POST /creative/session/{id}/activate-skill` 把 `skill_id` 写进会话行 `activated_skills` 列（需 `_migrate` 加列）；`/start` 时把 `activated_skills` 的 `system_extra` 一并注入 system prompt（复用 `build_role_system_prompt` 的注入路径）。
- **对话流徽标**：中栏每条 AI 思考块头部，若本轮命中的技能，显示「⚡ 技能名」徽标（仿 free canvas `fork_context.activated_skill`）。
- **无创**：角色静态 `skills_json` 技能链保持不变；本会话激活是叠加层。

---

## 3. 实施计划（分阶段 · 每阶段可独立验证）

- **Phase 0** 设计确认（本稿）+ 业务影响评估（已完成）
- **Phase 1** 多阶段展示：`prepareThinkingSteps` + N步徽标 + 失败步过滤 + 合并 → `vite build` 通过 ✅（2026-09-28）
- **Phase 2** 创作确认弹窗：`CreativeConfirmModal` → 不破坏 `/start` → `vite build` 通过 ✅（2026-09-28）
- **Phase 3** 存为文件：后端双写落盘（`agent._finish` + `sessions.write_output_file`）+ 前端文件徽标/下载（`downloadFileEntity`/`creativeSessionOutputFile`）+ `GET /output/{oid}/file` 端点 → 重启 7788 + 端点/落盘 roundtrip 验证 ✅（2026-09-28）
- **Phase 4** 技能加载：技能市场抽屉 `SkillMarketDrawer`（浏览 `/creative/skills` + 角色 scope 过滤 + 本会话激活）+ `POST /activate-skill` 写 `activated_skills` 列 + `/start` 注入 `_append_activated_skills` + 对话流 `⚡ 技能名` 徽标 → 重启 7788 + 端点/列迁移验证 ✅（2026-09-28）
- **Phase 5** 收尾：更新 `AGENTS.md` §3.x（设计笔记）/ `PROJECT_MAP.md` / `creative-workbench.md` 地图 + 当日工作日志；`py_compile` + 重启 7788 验证 ✅（2026-09-28）

## 6. 进度记录

- **2026-09-28**：完成调研（自由画布 aichat 前端源码 `AiChat-*/agentV2Store-*/CanvasPage-*` + 协议文档）+ 设计稿 + 业务影响评估三问。用户拍板：保留 WS / 重写 Workbench.vue / 接入完整技能市场 community（后者受 official_canvas 只读限制，落地为本地技能库市场）。
- **Phase 1 落地**（前端，`Workbench.vue`）：新增 `prepareThinkingSteps`/`isFailedStep`/`stepLabel`（移植自由画布归组语义：思考/工具/命中/缺失/决策 → 步骤，失败步过滤、连续同 label 合并）；`roundGroups` 增 `steps`；每轮头部加「✅ 已完成(N步)」徽标（失败步标红显示「⚠ N步完成·M步失败」）。`vite build` 通过。`rh-steps` CSS。
- **Phase 2 落地**（前端，`Workbench.vue`）：新增 `CreativeConfirmModal`（对标 confirm 卡：角色/模式/模型/阶段链/创作内容预览 + 取消/存草稿/确认）；「▶ 开始创作」改走 `openConfirm` → 确认才调现有 `start()`（后端零改动）。`vite build` 通过。`cf-*` CSS。
- **Phase 3 落地**（前后端）：后端 `sessions.write_output_file`/`read_output_file`（原子写 `outputs/workbench/{sid}/{oid}.json`）+ `agent._finish` 双写注入 `file_entity_id`/`file_path`（非致命 try/except）；`_creative_extras` 新增 `GET /creative/session/{sid}/output/{oid}/file`（`NOT_FOUND` 已登记）；前端 `api.js.creativeSessionOutputFile` + 成品卡「📄 文件」徽标与「📄 下载文件」按钮。重启 7788 后端点 404/文件 roundtrip 验证通过。
- **Phase 4 落地**（前后端）：后端 `sessions` 新增 `activated_skills` 列（`ensure_session_tables._add_col_if_missing` 幂等迁移）+ `update_session` 参数；`agent.build_system_prompt(activated_skill_ids=...)` + `_append_activated_skills`（消费 `skills.get_skill().system_extra`，异常不阻断）；5 处 `/start` 调用点注入；`_creative_extras` 新增 `POST /creative/session/{sid}/activate-skill`；前端 `SkillMarketDrawer` 抽屉（浏览 `/creative/skills`、按角色 scope 过滤 `scopeMatch`、一键激活 `toggleMarketSkill`、预设锁定禁激活）+ 对话流 `⚡ 技能名` 运行态徽标（`activatedSkillNames`）。重启 7788 后 `activated_skills` 列已存在于 `_work_snapshot.db`、端点 404 验证通过。
- **对话展示重排为 aichat 聊天形态**（2026-09-28 用户反馈「没啥变化」后补齐）：中栏每轮由「统计条 + 卡片堆」重排为**自由画布 aichat 消息形态**——左侧 🤖 头像 + 可折叠「✅ 已完成(N步)」思考步骤条（流式进行中自动展开逐步骤、完成后折叠回一行，`stepsUserOpened/Closed` 用户手动优先）+ 回答正文（自由回答/流式预览/产出里程碑直接当聊天内容）；本轮指标（⏱/🪙/命中/🧠）与能力 chips（本轮调用/MCP/Skills）全部收进步骤条展开区，聊天主轴只留回答。步骤行可点开原文/记笔记。Playwright 验收 `tests/verify_workbench_aichat.mjs` 全绿（旧 `.wb-round-head` 已移除、步骤条交互、无 JS 错误）。
- **验证说明**：受「禁止自动调用模型」红线约束，端到端行为（真实创作跑出步骤/确认后触发 /start / 激活技能实际注入）需用户在 UI 手动触发；已通过 `vite build` 机器判定 + `py_compile` + 重启 7788 后**真实端点探测**（skills 列表 200、output/file 404 NOT_FOUND、activate-skill 404 会话不存在）+ 落盘 roundtrip + 列迁移确认，未跑触发模型的 E2E。
- **下一步**：用户在 UI 手动验收四个特性（多阶段徽标 / 确认弹窗 / 文件徽标下载 / 技能市场抽屉激活）；如需可补 cover.webp 缩略图与远程 plaza 对接（需放开 official_canvas 只读）。

---

## 4. 用户已拍板决策（2026-09-28）

- **A. 后端传输**：✅ **保留现有 WS 推送**（`creative:{session_id}`）。前端渲染层移植自由画布「N步徽标/失败步过滤/合并」逻辑，后端仅给 `REC_TOOL` 补 `status` 字段，不重写推送层。
- **B. 范围**：✅ **重写 `Workbench.vue`**（用户选择，非推荐项）。落地方式 = **行为保全重构**：对话 UI 按自由画布 aichat 形态重做，但**保留全部既有功能契约**（10 类节点右栏流、预设锁定语义、成品下游出口、数据模型与 `/creative/*` 端点），不丢弃已验收行为（无创性兜底）。
- **C. 技能加载深度**：✅ **接入完整技能市场 community**（用户选择）。约束：自由画布远程 plaza 后端位于 `official_canvas/`（对 AI 只读，FS-04），无法扩展。工作台侧可行等价物 = 基于**已存在的 `/creative/skills` 本地端点**（list/create/import-bundle/delete/export/resources）做**本地技能库市场抽屉**（浏览/导入/一键本会话激活/运行态徽标）。若需真正远程 plaza，须放开 official_canvas 只读限制。

## 5. 重写范围与安全护栏（B 决策落地细则）

**重做（对话 UI 形态，对标自由画布 aichat）**
- 中栏思考流：每轮头部「✅ 已完成(N步)」徽标 + 失败步过滤 + 合并；AI 思考块头显示「⚡ 技能名」运行态徽标。
- 首次启动弹 `CreativeConfirmModal`（角色/模式/模型/阶段链/提示词预览 + 取消/存草稿/确认）。
- 成品卡加「📄 文件」徽标 + 预览/下载（file_entity 双写落盘）。
- 底部输入栏接入 `SkillMarketDrawer`（本地技能库市场）。

**保全（不得破坏的既有契约）**
- 右栏 `.wb-nodes` 10 类节点流（主题输入/意图解析/词库检索/词条命中/词条缺失/AI思考/提示词产出/出图生成/词条变更/成品 + 上下文压缩/记忆更新）。
- 预设锁定语义（角色/技能/模式会话级，仅模型下拉不锁）。
- 成品下游出口（复制英文/下载JSON/送文生图/换seed/收藏/存配方）。
- 数据模型与全部 `/creative/*` 端点（仅增量加 `activate-skill` 与 `output/{oid}/file`）。

---

## 6. 追加需求：成品 MD 双写 + 内置查看侧边栏（2026-09-28 下午）

> 用户：「JSON文件无法直观查看剧本，改成md格式文件，页面再内置一个md文件查看可折叠展开的侧边栏，展开不影响原有页面长宽高，类似弹窗。」

### 6.1 方案（增量/旁路/双写，无创性兜底）
- **落盘双写**：`sessions.write_output_file` 由单写 `.json` 改为**双写** `{oid}.md`（主文件，`render_output_md` 渲染的人读 Markdown）+ `{oid}.json`（原始结构化，程序消费不变）。`agent._finish` 注入 `file_path`(.md) / `file_json_path`(.json)。DB 与节点 content_snapshot 双写结构不动。
- **端点**：`GET /creative/session/{sid}/output/{oid}/file` 加 `fmt` 参数（`md` 默认 → `text/markdown` 纯文本；`json` → JSONResponse）。**旧记录兼容**：`.md` 文件缺失时 `read_output_md` 用已落盘 `.json` 即时渲染（改造前的历史成品在 UI 立即可读）。
- **渲染器**：新增 `server/creative/output_md.py` 纯函数（无 IO、无副作用）；scope 分支 script/plan/image；image 无提示词组时降级「## 原文回答」且不误标「**中文**：」；任何异常降级为「原始数据 JSON 代码块」（CLOSE-02）。
- **前端侧边栏**：`.mdv-mask`/`.mdv-drawer` `position:fixed` 右侧浮层抽屉（**脱离文档流 → 展开不参与父级布局，页面长宽高零变化**）；宽(940px)/窄(520px) `⇔` 切换；Esc（window 捕获）/点遮罩/✕ 三通道关闭；`mdToBlocks`+`mdInline` 极简 Markdown 解析 + **纯文本插值渲染（不用 v-html，XSS 天然免疫）**；`api.js` 新增 `_fetchText`（不拆 JSON 信封）+ `creativeSessionOutputMarkdown`。删除冗余 `creativeSessionOutputFile`（无调用方）。

### 6.2 机器验证（全部当场重跑、exit code 判定）
| 验证 | 结果 |
|---|---|
| `tests/unit/test_creative_output_md.py`（22 条：三 scope 渲染 / 降级不抛异常 / 双写 / 幂等 / md优先-json兜底 / 损坏json→None / `.part` 无残留） | ✅ 22 passed |
| 全量 `tests/unit` 回归 | ✅ 107 passed，EXIT=0 |
| Playwright `tests/verify_workbench_md_viewer.mjs`（确定性定位会话；断言 MD 渲染非 JSON / 布局不变量逐字节比对 / ⇔ 变宽 / Esc·遮罩·✕ 关闭 / 无失败请求与 JS 错误） | ✅ 3/3 连跑 ALL PASS |
| 运行时探测（重启 7788 后）：`?fmt=md` 旧记录即时渲染 200 text/markdown；`?fmt=json` 200；无 fmt 默认 md；不存在 → 404 | ✅ 全过 |
| `vite build`（含 api.js 去冗余后复建） | ✅ BUILD_OK |

**注意**：pytest 默认临时目录在 C 盘 Temp，触发 FS-01 拦截；本套测试 fixture 固定 `--basetemp=D:/AI/manju_agent/.tmp/...`（且每次用唯一目录名，pytest 复跑会 `rm_rf` 旧 basetemp 再次被拦）。

### 6.3 红线遵守
未触发任何模型调用（单测纯函数 + 端点用既有落盘记录）；Playwright 只读不写库；临时产物（`.tmp/pytest-*`、`.tmp/vite`）均在 D:/AI 内并在任务内清理（OPS-01/FS-03）。
