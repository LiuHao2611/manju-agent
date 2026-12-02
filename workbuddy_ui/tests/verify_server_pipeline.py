"""Deterministic verification of the server-side streaming pipeline (_push_ark_reply),
the exact code path the live ACP server uses to render replies. Covers:
  Bug1: a single reasoning source -> one agent_thought_chunk sequence (the duplicate
        DOM patch was removed from index.html; see verify_dom_patch_removed.py).
  Bug2: reply + reasoning stream as many partial agent_{message,thought}_chunk events
        (NOT one all-at-once message), reconstructing the original text.
"""
import importlib.util, time, json, sys

SPEC = "D:/AI/manju_agent/workbuddy_ui/server.py"
mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location("wbserver", SPEC))
spec = importlib.util.spec_from_file_location("wbserver", SPEC)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

cid = "20835799900999999"
mod._acp_extra[cid] = {"ts": time.time(), "events": []}

reasoning = ("思考过程：先分析用户意图，这是一段关于春天的描写请求；" * 12)
reply = ("春天来的时候，最先知道的是风。河边的柳枝悄悄抽出嫩芽，空气里有了湿润的甜。" * 12)

mod._push_ark_reply(cid, reply, msg_id=cid + "-m", u_id=cid + "-u",
                    user_text="你好，写一段春天的文字", reasoning=reasoning)

events = mod._acp_extra[cid]["events"]

def upd(e):
    if e.get("method") == "session/endTurn":
        return {"sessionUpdate": "session/endTurn"}
    return e.get("params", {}).get("update")

thought = [e for e in events if upd(e)["sessionUpdate"] == "agent_thought_chunk"]
msg = [e for e in events if upd(e)["sessionUpdate"] == "agent_message_chunk"]
other = [e for e in events if e["method"] == "session/endTurn" or upd(e)["sessionUpdate"] in
         ("usage_update", "session_info_update")]

# ordering: all thought chunks must precede all message chunks (thought-then-answer)
first_msg_idx = next((i for i, e in enumerate(events) if upd(e)["sessionUpdate"] == "agent_message_chunk"), None)
last_thought_idx = max((i for i, e in enumerate(events) if upd(e)["sessionUpdate"] == "agent_thought_chunk"), default=-1)
ordered = (last_thought_idx < first_msg_idx) if (thought and msg) else True

# reconstruct
rc = "".join(upd(e)["content"]["text"] for e in thought)
mc = "".join(upd(e)["content"]["text"] for e in msg)

# requestId consistency within thought + msg (single binding source)
t_rids = set(upd(e)["_meta"]["codebuddy.ai"]["requestId"] for e in thought)
m_rids = set(upd(e)["_meta"]["codebuddy.ai"]["requestId"] for e in msg)

# messageId consistency => 合并成一段（不碎片化）。前端 writer 表以 (type,messageId) 定位合并索引，
# messageId 每块不同 → 每块一张卡（用户截图"深度思考"碎片化根因）。必须唯一。
t_mids = set(upd(e)["messageId"] for e in thought)
m_mids = set(upd(e)["messageId"] for e in msg)

# no per-chunk status:completed (streaming, not one-shot)
chunk_statuses = [upd(e).get("status") for e in (thought + msg)]

result = {
    "total_events": len(events),
    "thought_chunk_count": len(thought),
    "message_chunk_count": len(msg),
    "other_events": [e["method"] if e["method"] == "session/endTurn" else upd(e)["sessionUpdate"] for e in other],
    "ordering_thought_before_message": ordered,
    "reasoning_reconstructed_ok": rc == reasoning,
    "message_reconstructed_ok": mc == reply,
    "thought_requestIds_unique": len(t_rids) == 1,
    "message_requestIds_unique": len(m_rids) == 1,
    "thought_msg_same_requestId": (t_rids == m_rids),
    "thought_messageId_unique(no_fragmentation)": len(t_mids) == 1,
    "message_messageId_unique(no_fragmentation)": len(m_mids) == 1,
    "any_chunk_has_status_completed": any(s == "completed" for s in chunk_statuses),
    "sample_thought_chunk_sizes": sorted(set(len(upd(e)["content"]["text"]) for e in thought)),
    "sample_message_chunk_sizes": sorted(set(len(upd(e)["content"]["text"]) for e in msg)),
}
# Bug1 verdict: exactly ONE thought sequence (one reasoning source) -> one card at frontend
result["bug1_single_reasoning_source"] = (len(thought) > 0 and len(t_rids) == 1)
# Bug2 verdict: many partial chunks + streaming (no all-at-once)
result["bug2_streaming_ok"] = (len(thought) > 1 and len(msg) > 1 and not result["any_chunk_has_status_completed"]
                               and result["ordering_thought_before_message"]
                               and result["reasoning_reconstructed_ok"] and result["message_reconstructed_ok"])

print(json.dumps(result, ensure_ascii=False, indent=2))
