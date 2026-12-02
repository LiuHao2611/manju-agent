# 官方右侧对话框：剧本创作 / 修正剧本 协议真值（2026-09-24 实测）

项目: 342647546071617536 · 会话: 5525578（AI 助手对话 · deepseek-v4.1-flash）· 右侧 AiChat 对话框

## 一、请求体（两条消息发送路径，均实测成功）

### 路径 A：with-agent（服务端异步运行）
POST /agent/conversations/{cid}/messages/with-agent
```json
{"content":"帮我写一个90年代北方县城青春短剧《雨夜琴声》的剧本：先给出故事梗概、主要人物设定，再写第一集完整的分场",
 "project_id":"342647546071617536"}
```
响应: {"id":61477050,"conversation_id":5525578,"role":"user","content":"…","message_type":"message",…}
→ 消息落库后服务端异步运行，thinking 流逐条落库

### 路径 B：stream（前端流式 SSE）
POST /agent/v2/conversations/{cid}/messages/stream
```json
{"content":"…","project_id":"342647546071617536","model_name":"deepseek-v4.1-flash",
 "client_request_id":"uuid","sse_connection_id":"uuid"}
```
→ 返回 SSE 事件流（本会话完整流 313865B / 223653B 已存盘）

## 二、SSE 事件序列（创作场景 3188 事件）

| 顺序 | 事件 | 负载要点 |
|---|---|---|
| 1 | trace_context | conversation_id/project_id/agent_node_id:0/client_request_id/sse_connection_id/root_trace_id/run_segment_id/conversation_turn_id/request_message_id/timestamp |
| 2 | thinking_reset | {conversation_id, timestamp} |
| 3 | progress | {"content":"正在理解您的请求","is_result":false,"source":"analyzing","message_id":…} |
| 4 | progress | {"content":"操作未成功，正在为您调整方案后重试","source":"tool_error"}（工具失败降级） |
| 5 | text_delta ×3182 | {"delta":"《"}逐词流式，拼接=4772 字完整剧本 |
| 6 | result | {"content":"完整回复正文"} |
| 7 | task_complete | {conversation_id, timestamp} |
| — | quick_actions | 创作场景**无**；修正场景有（见下） |

## 三、修正剧本场景（第二轮，2463 事件）

- 请求体同路径 A/B，content="剧本的陆川冲突感不够，把第3场改成雨夜相遇版本，再强化马文昌作为反派的压迫感"
- SSE：trace_context→thinking_reset→progress(analyzing)→text_delta×2257(3494字修正稿)→result→task_complete→**quick_actions×1**
- quick_actions 真值：
```json
{"quick_actions":[
  {"label":"继续写场4B教导处交锋","action_type":"send_message","payload":{"text":"继续写场4B教导处交锋"},"style":"default"},
  {"label":"马…","action_type":"send_message","payload":{…},"style":"default"}]}
```

## 四、运行轨迹（落库消息序列，工具调用真相）

创作轮：
- user message | 帮我写一个90年代北方县城青春短剧《雨夜琴声》的剧本…
- assistant thinking | 正在理解您的请求
- assistant thinking | 🔧 正在执行 skill_read...        ← 调用工具：skill_read（读项目文档/剧本）
- assistant message | ❌ 错误: _run_conversation.<locals>.on_tool_result() takes from 2 to 3 positional arguments but 4 were given
                                                    ← 官方后端工具回调 bug，工具失败
- assistant thinking | 操作未成功，正在为您调整方案后重试
- assistant message | 《雨夜琴声》创作说明：…（4772 字完整剧本）

修正轮：同构（thinking→工具→降级→正文 3494 字→quick_actions）

## 五、关键结论（本地 stub 对齐用）
1. 普通对话（非技能）场景工具调用 = **skill_read**（技能场景 = asset_folder），均触发官方 on_tool_result bug → 降级纯文本
2. 创作/修正剧本 = 纯文本流式回复（text_delta），不建节点、不耗积分（文本免费）
3. quick_actions 触发条件：回复末尾有可执行动作时（修正轮有"继续写场4B"，创作轮无）
4. 模型：deepseek-v4.1-flash（会话级 model_name 入 stream 请求体）
5. 完整剧本输出格式：梗概(一句话+300字+主题基调)→人物表→分场(场1~场12 含 ★集尾悬念)→下一步可选
