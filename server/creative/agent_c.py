# -*- coding: utf-8 -*-
"""创作工作台 · 标准 AgentC 内核（2026-09-21 重构）。

推翻旧 agent.py 的手写函数式编排（start_creation → _run_loop → _run_chat_round 那套
散落的模块级函数），改造成对齐本仓库「标准 AgentC」契约（server/director/agent_interface.py）
的实现：

  - CreativeAgent(BaseAgent) 实现 AgentInterface 四方法
    （init/run/rollback/get_status，BaseAgent 已给默认，本类只实现 run）。
  - 复用标准 AgentContext / AgentResult / AgentStatus 信封，不再自己造 dict。
  - run(ctx) 内部是搬运自 OpenAI Agents SDK 的 Runner turn loop：
        call model → 解析 tool_calls → 执行工具 → 回填 → 循环 → final output
    并融入 Pydantic-AI 的 UsageLimits 思想（MAX_ROUNDS / MAX_TOOL_CALLS 熔断）与
    Agent C Framework 的事件驱动流式（映射本仓 ST.publish_* WS 事件）。

底层 helper（_run_chat_round / _assistant_msg / _parse_args / _llm_failure_reason /
_current_model / _MARK_RE / is_stopped）直接从 creative.agent 复用（函数级惰性 import，
避免循环依赖、也避免重复造轮子，符合最高规范「禁止重复造轮子」）。

外部接线保持不变：start_creation / refine_creation / run_creation_async /
run_refine_async 仍是 routers / _creative_extras 的入口，签名与返回形状不变；只是内部
不再直接跑 _run_loop，而是构建标准 AgentContext 后交由 CreativeAgent.run()。

红线：本模块不主动调用模型；LLM 调用只发生在 run() 被上游在用户动作驱动下触发时，
且经由 creative.llm.chat / chat_stream（由 _run_chat_round 封装）。
"""
import json
import logging
import time

from director.agent_interface import AgentContext, AgentResult
from director.agents.base import BaseAgent

logger = logging.getLogger("creative.agent_c")

# 循环熔断（搬运 Pydantic-AI UsageLimits 思想：限制回合数/工具调用数，避免模型无限循环）
MAX_ROUNDS = 8
MAX_TOOL_CALLS = 8

# 达到调用上限后强制收尾的提示（与旧 _run_loop 行为一致）
_FORCE_OUTPUT_PROMPT = (
    "工具调用已达上限，请停止查词，直接给出最终结果：像聊天一样用自然语言作答"
    "（要出图的英文提示词、或剧本/分镜的结构化数据，按约定放进 ``` 代码块）。"
)


class CreativeAgent(BaseAgent):
    """创作内核 · 标准 AgentC 实现（对齐 server/director 的 AgentInterface 契约）。

    只实现 run()；init/get_status/rollback 复用 BaseAgent 默认实现
    （init 存 ctx、get_status 返回 _status 快照、rollback 默认 no-op）。
    """

    agent_id = "AGENT-CREATIVE"
    agent_name = "CreativeAgent"

    def run(self, ctx: AgentContext) -> AgentResult:
        self._set_state("running", 0.0)
        self._log("agent_run", level="info")

        p = ctx.params or {}
        conn = p.get("conn")
        session_id = p.get("session_id")
        messages = p.get("messages") or []
        stream = bool(p.get("stream", False))
        model = p.get("model")
        trace_id = ctx.trace_id
        round_no = int(p.get("round_no", 1))
        max_tokens = int(p.get("max_tokens", 2400))
        # 注：used_tags / missing_tags 必须传「调用方同一 list 对象」，run 内原地 append
        # 才能回传给 start_creation / refine_creation（旧 _run_loop 契约）。空列表是 falsy，
        # 所以不能用 `or []`，必须用 is None 判定默认值，否则调用方的 list 不会被改写。
        used_tags = p.get("used_tags")
        if used_tags is None:
            used_tags = []
        missing_tags = p.get("missing_tags")
        if missing_tags is None:
            missing_tags = []
        stop_check = p.get("stop_check")

        # 复用已验证的底层 helper（惰性 import，避免与 creative.agent 循环依赖）
        from creative import sessions as S, stream as ST, tools as T
        from creative.agent import (
            is_stopped, _run_chat_round, _assistant_msg, _parse_args,
            _llm_failure_reason, _current_model, _MARK_RE, _push_record,
        )

        tool_calls_used = 0
        final_text, final_ukw, final_dur = "", {}, 0

        for rnd in range(MAX_ROUNDS):
            # 用户中断（复用 creative.agent 的 stop 标志，前端停止按钮驱动）
            if (stop_check and stop_check(session_id)) or is_stopped(session_id):
                self._set_state("aborted", (rnd + 1) / MAX_ROUNDS)
                return AgentResult(
                    status="failed",
                    data={"aborted": True, "reason": "用户中断", "tool_calls": tool_calls_used},
                    warnings=["user_stop"],
                )

            rc = _run_chat_round(conn, session_id, messages, [T.TOOL_SPEC], 0.7,
                                max_tokens, stream, trace_id, round_no, S, ST, model=model)
            if rc is None:
                self._set_state("failed", (rnd + 1) / MAX_ROUNDS)
                return AgentResult(
                    status="failed",
                    data={"aborted": True, "reason": _llm_failure_reason(),
                          "tool_calls": tool_calls_used},
                    error={"code": "LLM_FAILED"},
                )
            content, calls, dur, ukw = rc

            # 文本标记降级通道（模型不支持 Function Calling 时，用 SEARCH[...] 触发工具）
            if not calls:
                marks = _MARK_RE.findall(content)
                if marks and tool_calls_used < MAX_TOOL_CALLS:
                    calls = [{
                        "id": "mark_%d" % i,
                        "function": {"name": T.TOOL_NAME,
                                     "arguments": json.dumps({"query": q})},
                    } for i, q in enumerate(marks[:3])]

            if not calls:
                final_text, final_ukw, final_dur = content, ukw, dur
                self._set_state("done", 1.0)
                return AgentResult(status="success", data={
                    "final_text": final_text, "final_ukw": final_ukw,
                    "final_dur": final_dur, "tool_calls": tool_calls_used,
                    "aborted": False,
                })

            # 执行工具调用（搬运 OpenAI Runner：append assistant msg → 逐个执行 → append tool result）
            messages.append(_assistant_msg(content, calls))
            for call in calls:
                if tool_calls_used >= MAX_TOOL_CALLS:
                    logger.info("[agent_c] tool call limit reached, force output")
                    break
                if (stop_check and stop_check(session_id)) or is_stopped(session_id):
                    self._set_state("aborted", (rnd + 1) / MAX_ROUNDS)
                    return AgentResult(
                        status="failed",
                        data={"aborted": True, "reason": "用户中断", "tool_calls": tool_calls_used},
                        warnings=["user_stop"],
                    )
                tool_calls_used += 1
                fn = call.get("function") or {}
                args = _parse_args(fn.get("arguments"))
                q = args.get("query", "")
                cat = args.get("category")

                node = S.add_node(conn, session_id, "词库检索",
                                  title='查词「%s」' % (q or "?"), status="进行中",
                                  content={"query": q}, round_no=round_no)
                ST.publish_node_update(session_id, node, trace_id)

                t1 = time.time()
                result = T.dispatch(fn.get("name"), {"query": q, "category": cat}, conn=conn)
                tdur = int((time.time() - t1) * 1000)

                hit = bool(result.get("hit"))
                S.update_node(conn, node["node_id"], status="完成" if hit else "警告",
                              content={"query": q, "result": result})
                ST.publish_node_update(session_id, node, trace_id)

                hits = result.get("hits") or []
                if hit:
                    for h in hits:
                        used_tags.append({"zh": h.get("zh"), "en": h.get("en"),
                                          "category": h.get("category"), "tag_id": h.get("tag_id")})
                if result.get("missing"):
                    mt = dict(result["missing"])
                    mt.setdefault("confidence", 0.8)
                    missing_tags.append(mt)

                rec = S.add_record(conn, session_id, S.REC_TOOL,
                    summary='查词「%s」→ %s（%d 条）' % (q, "命中" if hit else "未命中", len(hits)),
                    full_text=json.dumps(result, ensure_ascii=False),
                    node_id=node["node_id"], tool_data=result, duration_ms=tdur,
                    model=_current_model(), round_no=round_no,
                    trace_id=trace_id)
                ST.publish_tool_result(session_id, rec["record_id"], q, hit, hits=hits,
                                       missing=result.get("missing"), trace_id=trace_id)
                # 落库记录推 WS（与旧 _run_loop 一致：让查词结果实时出现在思考流）
                _push_record(conn, session_id, S, ST, rec, trace_id)
                messages.append({"role": "tool", "tool_call_id": call.get("id"),
                                 "content": json.dumps(result, ensure_ascii=False)})
            else:
                continue
            # 达到上限 → 再问一次要求直接产出
            messages.append({"role": "user", "content": _FORCE_OUTPUT_PROMPT})

        # 超过 MAX_ROUNDS 仍未收尾：返回已累积结果（与旧 _run_loop 行为一致）
        self._set_state("done", 1.0)
        return AgentResult(status="success", data={
            "final_text": final_text, "final_ukw": final_ukw, "final_dur": final_dur,
            "tool_calls": tool_calls_used, "aborted": False,
            "warnings": ["max_rounds_reached"] if not final_text else [],
        })


def run_agent(ctx: AgentContext) -> AgentResult:
    """标准 AgentC facade（搬运 OpenAI Runner.run）：构建 Agent → init → run → 返回 AgentResult。

    上游（start_creation / refine_creation）调用本函数，把标准 AgentContext 交给
    CreativeAgent 执行，拿回标准 AgentResult，再把 .data 当作旧 loop 字典继续后续处理。
    """
    agent = CreativeAgent()
    agent.init(ctx)
    return agent.run(ctx)
