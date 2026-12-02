# 官方「剧本策划助手」技能运行协议真值（2026-09-24 抓包）

项目: 342647546071617536 · 会话: 5533754 · 技能: script-planning-optimizer-i2（剧本策划助手，updream 官方）

## 一、技能发现与激活链（请求 URL 全链）

1. GET  /api/skills/community?sort=hot&page=1&page_size=12         → 技能市场列表（total=161）
2. GET  /api/skills/my-activations                                → 我的技能（已激活列表）
3. GET  /agent/skills/projects/{project_id}/disabled              → 项目禁用技能
4. POST /api/skills/plugin/{dir}/launch-spec                      → 技能启动规格
       body: {"source_entry":"home_chat_fork","project_id":"342647546071617536"}
       （project_id 必须字符串，int 会 422 "project_id 格式不正确"）
5. POST /api/skills/plugin/{dir}/bind-agent-node                  → 画布绑定 Agent 技能节点
6. POST /agent/v2/conversations/{src_cid}/fork-turn               → fork 技能会话
7. POST /agent/v2/conversations/{cid}/seed-messages               → 种子消息注入
8. GET  /api/skills/community/{dir}                               → 技能详情
9. GET  /api/skills/community/{dir}/examples/default              → 默认示例（画布快照）

## 二、消息发送（技能运行触发）两条路径

### 路径 A：with-agent（本次实测成功）
POST /agent/conversations/{cid}/messages/with-agent
body: {"content":"根据项目里的剧本，先做剧本诊断报告：…","project_id":"342647546071617536"}
响应: {"id":61469400,"conversation_id":5533754,"role":"user","content":"…","message_type":"message",…}
→ 服务端异步运行，thinking 流落库为 message_type=thinking

### 路径 B：stream（前端流式，本次实测响应体）
POST /agent/v2/conversations/{cid}/messages/stream
body: {"content":"","project_id":"342647546071617536","model_name":"","client_request_id":"…","sse_connection_id":"…"}
响应 SSE 事件序列（1006B）：
  trace_context  → {conversation_id, project_id, agent_node_id, client_request_id, sse_connection_id,
                     root_trace_id:"atr_…", run_segment_id:"ars_…", conversation_turn_id:"turn_{cid}_{mid}",
                     request_message_id, timestamp}
  thinking_reset → {conversation_id, timestamp}
  progress       → {"content":"正在理解您的请求","is_result":false,"source":"analyzing","message_id":…}
  error          → {"error":"当前请求参数或素材不符合模型要求，请检查参考素材、提示词和模型能力后重试",…}
  （本次 content 为空故报错；正常技能运行=thinking→progress×N→text_delta×N→result→task_complete→quick_actions）

## 三、技能运行轨迹（with-agent 实测，会话 5533754 消息序列）

- user message      | 根据项目里的剧本，先做剧本诊断报告：…
- assistant thinking | 🤔 正在分析您的请求...
- assistant thinking | 我先读项目里的剧本，再做诊断报告。
- assistant thinking | 🔧 正在执行 asset_folder...   ← 技能运行调用工具：读项目资产
- assistant message  | ❌ 错误: _run_conversation.<locals>.on_tool_result() takes from 2 to 3 positional arguments but 4 were given
                    ← 官方后端 bug（工具结果回调参数数量错误），本次运行失败

## 四、技能元数据真值（launch-spec 响应 + 技能详情）

- plugin: {plugin_id, skill_dir, version:1, name:"剧本策划助手", source:"personal", author:"updream官方"}
- input_types:["document"] · output_types:["text"] · agent_mode:"single_agent" · agent_count:1
- agent_opening_prompt（系统提示词）:
  "先判断输入是已有故事还是初步想法。执行三维诊断分析世界观、人物与冲突，
   建立包含不可改核心的控制层。在用户确认修改路线后，严禁直接跳过结构设计，
   须依次输出诊断报告、深化大纲及剧本正文，并根据需要同步至画布或项目资产。"
- output_artifacts（4 输出，均在 x:760）:
  diagnostic_report     剧本诊断报告      y:36   text
  story_outline         深化故事大纲      y:112  text
  script_content        剧本正文/改写     y:188  text
  character_world_file  人物与世界观设定  y:264  text
- input_topology: agent_main(agent, x520,y150) ← input_document_2(document, x80,y160) 一条边
- permission_state:"available" · manifest_status:"valid"

## 五、Agent 技能节点结构（画布 /api/canvas-nodes/project/{id} 真值）

节点「第120次放手_第1集_Seedance视频提示词」(id 18308091) node_config 示例：
{
  conversation_id, mode:"agent_v2", backfilled:true, chain_role:"plan",
  backfill_source_agent_node_id,
  plugin: {plugin_id, skill_dir, version, name, description, source:"personal",
           author_user_id, author_name, author_type:"社区插件",
           agent_opening_prompt, input_types, output_types, output_artifacts,
           manifest_status, permission_state, recommended_models:{video:"sed2"},
           input_topology:{nodes:[agent_main, input_document_2], edges:[document→agent]}}
}

## 六、关键结论
1. 官方技能运行 = 普通对话消息（with-agent 或 stream），服务端凭会话/节点上下文识别技能（activated_skill）
2. 技能运行会调用工具（asset_folder 读资产；可能还有 canvas 工具）——本次官方后端 on_tool_result bug 导致失败
3. 技能输出按 output_artifacts 在 x:760 竖排落画布（4 个 text 节点）
4. 文本模型免费：with-agent 触发 thinking 流不消耗积分
