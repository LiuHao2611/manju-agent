# 官方对话（Agent）协议全量清单与本地覆盖（2026-09-24 全量取证）

来源：官方前端打包 JS 静态端点提取（41 模板） + 官方 API 动态抓包真值（token 实测）+ 官方页面交互验证。

## 一、对话核心（conversationsApi）

| 端点 | 方法 | 请求体 | 官方响应真值 | 本地 |
|---|---|---|---|---|
| /agent/conversations/project/{pid} | GET | - | {conversations:[{id,project_id,model_name,title,ctime,mtime}]} | ✅ |
| /agent/conversations/project/{pid} | POST | {title} | {id,project_id,model_name,title,ctime,mtime} | ✅ |
| /agent/conversations/{id}/messages/with-agent | POST | {content,project_id} | {id,conversation_id,role:user,...} | ✅ |
| /agent/v2/conversations/{id}/messages/stream | POST | {content,project_id,model_name,client_request_id,sse_connection_id} | SSE: trace_context→thinking_reset→progress→text_delta×N→result→task_complete→quick_actions | ✅ |
| /agent/v2/conversations/{id}/messages | GET | ?last_ctime=&include_answer_feedback= | [消息数组（thinking/progress/message/quick_reply/ask_user_question）] | ✅ |
| /agent/v2/conversations/{id}/fork-turn | POST | {user_content,marker_content} | {user_message:{...},fork_marker:{...}} | ✅ |
| /agent/v2/conversations/{id}/seed-messages | POST | {messages:[{role,content,message_type}]} | {messages:[{id,role,content,message_type,ctime}]} | ✅ 新增 |
| /agent/v2/conversations/{id}/stop | POST | {agent_node_id} | {success,locked} | ✅ 新增 |
| /agent/conversations/{id}/task | DELETE | - | {success} | ✅ 新增 |
| /agent/v2/conversations/{id}/status | GET | - | {conversation_id,is_running,can_subscribe,stop_requested,media_committed,confirm_pending,plan_mode:{active,approved,status,plan,plan_path,asset_node_id,file_entity_id,validation,approved_at,updated_at,plan_revision,content_hash,approved_revision,approved_content_hash},...} | ✅ |
| /agent/v2/conversations/{id}/subscribe | GET | SSE | canvas_updated 事件 | ✅ |
| /agent/v2/conversations/{id}/confirm | POST | {approved,confirm_id,items,shared_args,card_version,agent_node_id} | {success,message} | ✅ |
| /agent/v2/conversations/{id}/confirm/{cap}/capabilities | GET | - | {confirm_id,card_version,items} | ✅ |
| /agent/v2/conversations/{id}/confirm/{cap}/prompt-optimize | POST | {prompt} | {optimized_prompt,status} | ✅ 新增 |
| /agent/v2/conversations/{id}/plan-mode | POST | {active,plan,plan_path,asset_node_id,file_entity_id,plan_revision,content_hash} | {plan_mode:{...},execution_tracker:{...}} | ✅ 新增 |
| /agent/v2/conversations/{id}/messages/{mid}/edit | POST | {content} | {id,conversation_id,role,content,message_type,ctime,mtime} | ✅ 新增 |
| /agent/conversations/{id} | PATCH | {title} | 会话对象 | ✅ 新增 |
| /agent/conversations/{id} | DELETE | - | {success,message} | ✅ 新增 |
| /agent/v2/conversations/{id}/answer-feedback | POST | {message_id,rating,reason_codes,detail,version} | {status,feedback} | ✅ 新增 |
| /agent/v2/conversations/{id}/answer-feedback/exposures | POST | {message_ids,client_request_id} | {ok,count} | ✅ 新增 |

## 二、子代理（subagentApi）

| 端点 | 方法 | 请求 | 官方响应真值 | 本地 |
|---|---|---|---|---|
| /agent/v2/subagent/global-config | GET | - | {subagent_enabled:false} | ✅ 新增 |
| /agent/v2/subagent/status | GET | ?project_id= | {phase,status_summary,pre_gen_queries,pending_suggestions_count,auto_organize_enabled} | ✅ |
| /agent/v2/subagent/wake | POST | ?project_id= | {status} | ✅ |
| /agent/v2/subagent/{id}/retry | POST | {} | {status,detail} | ✅ 新增 |
| /agent/v2/subagent/suggestions | GET | ?project_id= | {suggestions:[]} | ✅ |
| /agent/v2/subagent/accept | POST | {suggestion_id,action,modified_folder_id}?project_id= | {status,detail} | ✅ 新增 |
| /agent/v2/subagent/toggle | POST | ?project_id=&enabled= | {status} | ✅ 新增 |
| /agent/v2/subagent/dispatch | POST | {task_type,project_id,params} | {status,data} | ✅ 新增 |

## 三、技能（agentSkillApi / skillStudioApi / skillTestApi）

| 端点 | 方法 | 请求 | 官方响应真值 | 本地 |
|---|---|---|---|---|
| /agent/skills/projects/{pid}/disabled | GET | - | {skills:[],skill_budget:null} | ✅ |
| /agent/skills/projects/{pid}/disabled/{sid} | POST | - | {skills,skill_budget} | ✅ 新增 |
| /agent/skills/projects/{pid}/disabled/{sid} | DELETE | - | {skills,skill_budget} | ✅ 新增 |
| /agent/skills/plaza/{sid}/activate | POST | - | {status,activated} | ✅ 新增 |
| /agent/skills/plaza/{sid}/activate | DELETE | - | {status,activated:false} | ✅ 新增 |
| /agent/skill-studio/session/start | POST | {skill_dir} | {session_id,skill_dir} | ✅ 新增 |
| /agent/skill-studio/edit | POST | - | {status} | ✅ 新增 |
| /agent/skills/test-conversation | POST | {skill_dir,reset} | {conversation_id,skill_dir,reset} | ✅ 新增 |
| /agent/skills/test-quota | GET | - | {image_remaining:-1,video_remaining:-1,image_limit:0,video_limit:0,is_member:false,tier:origin,skip_billing:false} | ✅ 新增 |
| /agent/skills/test-run/stop | POST | {session_id} | {status,stopped} | ✅ 新增 |

## 四、对话 SSE 事件流（官方真值序列）
trace_context（conversation_id/project_id/agent_node_id:0/client_request_id/sse_connection_id/root_trace_id/run_segment_id/conversation_turn_id/request_message_id/timestamp）
→ thinking_reset → progress(analyzing"正在理解您的请求") → [progress(tool_error"操作未成功，正在为您调整方案后重试")] → text_delta×N → result → task_complete → [quick_actions{label,action_type:send_message,payload:{text},style:default}]

## 五、关键机制
1. thinking 步数徽标"已完成 (N步)"= 官方前端原生（thinking_completed/thinking_step_count i18n）；步数 = 归组 thinking+progress 消息数；tool_error/失败步骤被 isFailedStep 过滤、连续相同步骤被 mergeRepeatedSteps 合并（官方源码索引-DXkZcNBX.js prepareThinkingSteps）
2. 剧本创作/修正 = 纯文本流式回复（不建节点不耗积分）；工具链 skill_read（读项目文档）→ 失败降级"操作未成功，正在为您调整方案后重试"
3. quick_actions 触发：回复末尾有可执行动作时返回（修正轮有、纯创作轮无）
4. 确认卡：confirm 提交 → 后端创建画布节点 + 写执行流消息 + subscribe 推送 canvas_updated
5. 会话标题：首条用户消息生成（历史列表可区分）
