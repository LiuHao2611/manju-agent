# -*- coding: utf-8 -*-
"""创作内核 · 标准 AgentC 重构回归（机器判定；EXIT!=0 即失败）。

验证目标：2026-09-21 把创作主循环从手写 _run_loop 重构为标准 AgentInterface 实现
（creative.agent_c.CreativeAgent），start_creation / refine_creation 现在构建标准
AgentContext 后交给 run_agent(ctx) 执行。

全程不调用真实模型 / 不碰数据库：在边界处 monkeypatch
（creative.llm.chat 之下的 _run_chat_round / creative.tools.dispatch / creative.sessions /
creative.stream），只验证「编排契约」是否正确：

  [1] 接线：creative.agent.run_agent 即 agent_c.run_agent（标准 AgentC 链路已挂上）。
  [2] 无工具路径：模型直接给出最终文本 → status=success、final_text 正确、aborted=False、tool_calls=0。
  [3] 工具路径：模型发起 search 工具 → run 调 T.dispatch 命中词条 → 调用方 used_tags
       被原地 append（list 同一对象，证明「返回后 _finish 能拿到 used_tags」）；tool_calls>=1、最终 final_text 落定。
  [4] 用户中断：is_stopped 返回 True → 返回 aborted=True（旧调用方据此走 _abort 分支）。
  [5] 模型失败：_run_chat_round 返回 None → 返回 aborted=True（reason 非空）。

运行：python tests/verify_creative_agentc.py
（依赖：server/ 在 sys.path；仅需标准库 unittest.mock）
"""
import sys
sys.path.insert(0, r"D:\AI\manju_agent\server")

from unittest.mock import patch, MagicMock
import creative.agent as A
import creative.agent_c as ac
from director.agent_interface import AgentContext, AgentResult

REPORT = r"D:\AI\manju_agent\.tmp\verify_agentc_report.txt"
lines = []
fails = 0

def ok(cond, msg):
    global fails
    lines.append(("PASS" if cond else "FAIL", msg))
    if not cond:
        fails += 1
    return cond

# ---------- 边界 mock 构造 ----------
def build_mocks(rc_returns, stop_seq=None):
    sess = MagicMock()
    sess.add_node.return_value = {"node_id": "n1"}
    sess.update_node.return_value = None
    sess.add_record.return_value = {"record_id": "r1"}
    stream = MagicMock()
    tools = MagicMock()
    tools.dispatch.return_value = {
        "hit": True,
        "hits": [{"zh": "猫", "en": "cat", "category": "动物", "tag_id": "t1"}],
        "missing": None,
    }
    rc_iter = iter(rc_returns)
    def fake_run_chat_round(conn, session_id, messages, tlist, temp, max_tokens,
                            stream_flag, trace_id, round_no, S, ST, model=None):
        return next(rc_iter)
    stop_iter = iter(stop_seq or [])
    def fake_is_stopped(sid):
        try:
            return next(stop_iter)
        except StopIteration:
            return False
    return sess, stream, tools, fake_run_chat_round, fake_is_stopped

def build_ctx(used_tags, missing_tags, stop_check=None, model=None):
    return AgentContext(
        trace_id="tr1", project_id="proj1",
        params={
            "conn": None, "session_id": "s1",
            "messages": [{"role": "user", "content": "画一只猫"}],
            "stream": False, "model": model, "round_no": 1,
            "max_tokens": 2400, "used_tags": used_tags, "missing_tags": missing_tags,
            "stop_check": stop_check,
        },
    )

def run_with(rc_returns, stop_seq, used_tags, missing_tags, stop_check=None):
    sess, stream, tools, frc, fis = build_mocks(rc_returns, stop_seq)
    ctx = build_ctx(used_tags, missing_tags, stop_check=stop_check)
    import creative.sessions as S_mod
    import creative.stream as ST_mod
    import creative.tools as T_mod
    with patch.object(S_mod, "add_node", sess.add_node), \
         patch.object(S_mod, "update_node", sess.update_node), \
         patch.object(S_mod, "add_record", sess.add_record), \
         patch.object(ST_mod, "publish_node_update", stream.publish_node_update), \
         patch.object(ST_mod, "publish_tool_result", stream.publish_tool_result), \
         patch.object(ST_mod, "publish_record_append", stream.publish_record_append), \
         patch.object(T_mod, "dispatch", tools.dispatch), \
         patch.object(A, "_run_chat_round", frc), \
         patch.object(A, "is_stopped", fis), \
         patch.object(A, "_current_model", lambda: "mock-model"):
        res = ac.run_agent(ctx)
    return res, ctx

# ---------- [1] 接线 ----------
ok(A.run_agent is ac.run_agent,
   "[1] creative.agent.run_agent 即 agent_c.run_agent（标准 AgentC 链路已接线）")

# ---------- [2] 无工具路径 ----------
ut, mt = [], []
res, ctx = run_with([("这是一只猫的提示词：cat", [], 120, {})], None, ut, mt)
ok(res.status == "success", "[2] 无工具路径 status=success（实际=%r）" % res.status)
ok(res.data.get("final_text") == "这是一只猫的提示词：cat", "[2] final_text 正确")
ok(res.data.get("aborted") is False, "[2] aborted=False")
ok(res.data.get("tool_calls") == 0, "[2] tool_calls=0")
ok(ut == [] and mt == [], "[2] 无工具时 used/missing_tags 不被改动")

# ---------- [3] 工具路径：原地 append + 同一 list 对象 ----------
call_a = {"id": "c1", "function": {"name": "search_dictionary",
                                    "arguments": '{"query": "猫"}'}}
ut, mt = [], []
res, ctx = run_with(
    [("先查词 SEARCH 一下", [call_a], 130, {}),
     ("最终提示词：a cat sitting", [], 140, {})],
    None, ut, mt)
ok(res.status == "success", "[3] 工具路径 status=success（实际=%r）" % res.status)
ok(res.data.get("tool_calls") >= 1, "[3] tool_calls>=1（实际=%r）" % res.data.get("tool_calls"))
ok(res.data.get("final_text") == "最终提示词：a cat sitting", "[3] 最终 final_text 落定")
ok(len(ut) == 1 and ut[0].get("zh") == "猫", "[3] 调用方 used_tags 被原地 append（猫）")
ok(ctx.params["used_tags"] is ut, "[3] 传入的 used_tags 与 ctx 内是同一 list 对象（契约）")
ok(res.data.get("aborted") is False, "[3] aborted=False")

# ---------- [4] 用户中断 ----------
ut, mt = [], []
res, ctx = run_with([("x", [], 1, {})], [True], ut, mt)
ok(res.data.get("aborted") is True, "[4] is_stopped=True → aborted=True")
ok(mt == [] and ut == [], "[4] 中断时 used/missing_tags 不被改动")

# ---------- [5] 模型失败 ----------
ut, mt = [], []
res, ctx = run_with([None], None, ut, mt)
ok(res.data.get("aborted") is True, "[5] _run_chat_round=None → aborted=True")
ok(bool(res.data.get("reason")), "[5] 失败 reason 非空（%r）" % res.data.get("reason"))

# ---------- 汇总 ----------
summary = "ALL_PASS" if fails == 0 else "HAS_FAIL(%d)" % fails
lines.append(("====", "summary=%s" % summary))
with open(REPORT, "w", encoding="utf-8") as f:
    for tag, msg in lines:
        f.write("%-5s %s\n" % (tag, msg))

print("VERIFY_CREATIVE_AGENTC_" + ("OK" if fails == 0 else "FAIL"))
sys.exit(1 if fails else 0)
