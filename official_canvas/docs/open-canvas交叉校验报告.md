# open-canvas 源码 × 本地官方协议 交叉校验报告（2026-09-25）

> 目的：用开源参照（langchain-ai/open-canvas，MIT）交叉校验本地从官方抓包得到的 41 端点协议，识别"机制同构"与"官方自研"的边界。
> 证据：open-canvas `main` 分支源码（codeload 下载，1.5MB，解压于 `.tmp/refs/open-canvas-src/`）；本地官方真值 `docs/official_agent_protocol_full.md`；官方前端快照 `snapshot/official_v1/`。
> 性质：纯对照分析，**未改任何代码**。

---

## 〇、核心结论（先行）

1. **open-canvas 是"单文档 Artifact + 对话"架构，官方是"节点式无限画布 + 多模态节点"架构——两者数据模型不同**。官方不是 open-canvas 的拷贝，只是 AI 交互机制（thinking 流式、意图路由、确认人审）高度同构。
2. **修正此前误判**：上一份《开源方案全量对比》称"open-canvas 的 confirm/plan_mode/plan_revision/content_hash 字段与官方真值一致"——**源码实锤这是错的**。open-canvas **没有** plan_mode/content_hash/approved_revision 等字段；它的人审机制是 LangGraph 通用 `interrupt()`（无持久化卡片状态）。**官方 plan_mode 是自研协议**。
3. 官方 SSE 事件流（thinking_reset/progress/text_delta/result/task_complete）与 open-canvas 的 `<think>` 标签流式解析**机制同构**（都是"思考通道与回复通道分离"），但实现层级不同（官方后端主动拆事件 vs open-canvas 前端按标签切分）。

---

## 一、逐项交叉校验表

| # | 维度 | 官方（抓包真值/前端快照） | open-canvas（源码实锤） | 本地 8765 现状 | 判定 |
|---|---|---|---|---|---|
| 1 | **数据模型** | 节点式无限画布：10 类节点（text/image/video/audio/music/panorama/group/agent_v2）+ 连线 + 分组 child_node_ids | 单文档 Artifact（code/text）+ 高亮重写（highlightedCode/highlightedText）+ 版本 contents[] | 官方节点模型 1:1 搬运 + canvas.db 落库 | 官方自研（open-canvas 无参照） |
| 2 | **意图路由** | `_detect_intent`（自研，规则+LLM 混合；官方 ds() 黑盒） | `generatePath` → `dynamicDeterminePath`：**LLM bindTools + route_query schema + tool_choice**（LLM 函数调用式路由） | 本地 `_detect_intent` 关键词+规则 | 🟡 机制同构（LLM 路由思路可借鉴） |
| 3 | **对话流事件序** | SSE：trace_context → thinking_reset → progress(analyzing) → [tool_error] → text_delta×N → result → task_complete → [quick_actions] | Web Worker：chunk/done/error；`<think>` 标签流式拆 thinking/response（`extractThinkingAndResponseTokens`） | 本地 1:1 官方事件序 + thinking 落库 | 🟡 同构（思考/回复分离），实现层级不同 |
| 4 | **确认/人审** | **plan_mode 状态机**：{active,approved,status,plan,plan_path,asset_node_id,file_entity_id,validation,approved_at,updated_at,plan_revision,content_hash,approved_revision,approved_content_hash} + confirm 卡片（capabilities/items/card_version）→ 后端建节点/任务 | **LangGraph interrupt()**：图内暂停，前端继续/恢复，**无持久化卡片字段** | 本地 plan_mode 状态机 + 确认卡 1:1 | 🔴 **官方自研**（open-canvas 无此字段——修正上轮误判） |
| 5 | **技能体系** | 15 技能注册表 + skillStudio/skillTest + skill 广场（agent_opening_prompt/output_artifacts） | **无技能体系**：仅 quick actions（重写/翻译/加注释等）+ web search + reflection | 本地 15 技能全承载 | 🔴 官方自研（open-canvas 无参照） |
| 6 | **子代理/多图** | subagent 协议（global-config/status/wake/dispatch）+ 协作 canvasCollabSession | **5 个 LangGraph 图**：agent / reflection / thread_title / summarizer / web_search，Send/Command 动态 fan-out | 本地 8 个 subagent 端点协议壳（同步简化执行） | 🟡 思想同构（官方子代理≈open-canvas 多图） |
| 7 | **反思/记忆** | 官方 skill_read 读项目文档 + 修正轮 | **reflect 节点**：Reflections（用户风格/事实记忆）注入 prompt | 本地 `_skill_read_project_docs` + 主库剧本注入 | 🟡 弱同构（官方无 reflection 独立图） |
| 8 | **长文本** | 15k 字剧本、thinking 步数徽标、心跳/停止按钮 | generateArtifact 分节生成（schema/update ArtifactV3） | 本地真实 LLM 长文 + SSE 流式 + 停止 | 🟡 同构（分节/流式） |
| 9 | **架构/后端** | 自研前端（React19 搬运）+ 自研后端（私有） | Next.js + Supabase + LangGraph 云 + Web Worker | 本地 Python http.server + SQLite + 真实 LLM | 🔴 不可参照（open-canvas 依赖云服务，踩本地红线） |
| 10 | **协作** | Yjs CRDT（canvasCollabSession/timelineCollabBridge） | 无（单用户） | 本地单机（字段保留） | 🔴 open-canvas 无参照，官方=Yjs |

---

## 二、对本地实现的可借鉴点（仅登记，未执行）

| 可借鉴点 | 来源 | 本地现状 | 借鉴价值 |
|---|---|---|---|
| **LLM 工具调用式意图路由** | open-canvas `dynamicDeterminePath`（bindTools + route_query schema + tool_choice） | 本地 `_detect_intent` 关键词+规则 | 🟡 中：可把意图判定升级为 LLM tool-calling（更接近官方黑盒行为），但需用户确认 |
| **反思注入** | open-canvas reflect 节点（Reflections 记忆注入 prompt） | 本地主库资产/剧本注入 | 🟡 低：官方无 reflection 记忆体系，本地已对齐官方 |
| **多图 fan-out** | open-canvas 5 图 + Send/Command | 本地 subagent 同步简化 | 🟡 低：本地单机无并行场景 |
| **interrupt 通用机制** | LangGraph interrupt | 本地 plan_mode 已实现（比 open-canvas 更接近官方） | ⚪ 无：官方协议优于 open-canvas，无需借鉴 |

## 三、确认无借鉴价值的项（官方自研，open-canvas 无对应）

- plan_mode 状态机字段（plan_revision/content_hash/approved_revision 等）——官方自研，**本地已 1:1**，open-canvas 无此协议。
- 技能注册表/skillStudio/skillTest——官方自研，open-canvas 无技能体系。
- 节点式画布模型（10 类节点/连线/分组）——官方自研，open-canvas 单文档。
- Yjs 协作——官方直接用 Yjs，open-canvas 无协作。

## 四、残留修正记录

- 上轮《开源方案全量对比》§8/§9 对 open-canvas 的"字段同构"表述**有误**（plan_mode 字段非 open-canvas 来源），本报告已以源码实锤修正。官方 plan_mode 与 open-canvas interrupt 只是"人审"思想同源，字段与状态机为官方原创。

## 五、后续动作（仍仅登记）

1. [待定] 若需进一步提升意图判定准确率：参照 open-canvas tool-calling 路由改造本地 `_detect_intent`（须用户拍板，红线：禁止降级/兜底）。
2. [待定] 官方 plan_mode 协议已完备且优于 open-canvas——**无需**向 open-canvas 对齐，保持现状。
3. [待定] open-canvas 源码留存于 `.tmp/refs/open-canvas-src/` 作后续参照（不进入项目业务代码）。
