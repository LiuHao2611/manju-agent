"""End-to-end real-time streaming test.
POST a session/prompt, then read GET /_acp/{cid} as an SSE stream and timestamp each
agent_thought_chunk / agent_message_chunk. Asserts:
  - deltas arrive INCREMENTALLY over time (real-time, not one dump)
  - thought chunks share ONE messageId (no fragmentation into many cards)
  - answer chunks share ONE messageId
Requires the server to be pointed at tests/mock_ark_stream.py.
"""
import json, time, urllib.request, os, sys

BASE = "http://127.0.0.1:8900"
CID = "streamtest20261019"
REASON = "我正在仔细思考这个问题的解法，需要给出完整回答。"
ANSWER = "这是流式输出的正文，应该逐字出现，而不是一次性全部蹦出来。"


def post_prompt():
    # 唯一文本（时间戳 nonce）：避免服务端 5s 同文本去重导致重复运行被跳过
    nonce = str(int(time.time() * 1000))
    body = {"jsonrpc": "2.0", "id": 1, "method": "session/prompt",
            "params": {"sessionId": CID, "prompt": [{"type": "text", "text": "请流式回答测试问题 " + nonce}]}}
    req = urllib.request.Request(BASE + "/_acp/" + CID, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def read_sse(seconds=25):
    """Open "GET /_acp/{cid}"" and read events with timestamps until EOF/timeout."""
    req = urllib.request.Request(BASE + "/_acp/" + CID, headers={"Accept": "text/event-stream"})
    out = []
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=seconds) as resp:
        for raw in resp:
            if time.time() - t0 > seconds:
                break
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            d = line[5:].strip()
            if not d or d == "[DONE]":
                continue
            try:
                j = json.loads(d)
            except Exception:
                continue
            if j.get("method") == "session/endTurn":
                out.append({"t": round(time.time() - t0, 3), "kind": "endTurn"})
                continue
            u = j.get("params", {}).get("update")
            if not u:
                continue
            st = u.get("sessionUpdate")
            if st in ("agent_thought_chunk", "agent_message_chunk"):
                out.append({"t": round(time.time() - t0, 3), "kind": st,
                            "text": u.get("content", {}).get("text", ""),
                            "mid": u.get("messageId", "")})
            elif j.get("method") == "session/endTurn":
                out.append({"t": round(time.time() - t0, 3), "kind": "endTurn"})
    return out


post_resp = post_prompt()
print("POST resp:", post_resp[:160])
time.sleep(0.15)
events = read_sse()
thought = [e for e in events if e["kind"] == "agent_thought_chunk"]
msg = [e for e in events if e["kind"] == "agent_message_chunk"]
tspans = (thought[-1]["t"] - thought[0]["t"]) if len(thought) > 1 else 0
mspans = (msg[-1]["t"] - msg[0]["t"]) if len(msg) > 1 else 0
result = {
    "thought_chunks": len(thought),
    "message_chunks": len(msg),
    "thought_time_span_s": tspans,
    "message_time_span_s": mspans,
    "thought_messageIds": sorted(set(e["mid"] for e in thought)),
    "message_messageIds": sorted(set(e["mid"] for e in msg)),
    "thought_reconstructed_ok": "".join(e["text"] for e in thought) == REASON,
    "answer_reconstructed_ok": "".join(e["text"] for e in msg) == ANSWER,
    "got_endTurn": any(e["kind"] == "endTurn" for e in events),
    "first_timeline": events[:6],
}
all_ts = [e["t"] for e in events if e["kind"] in ("agent_thought_chunk", "agent_message_chunk")]
total_span = (max(all_ts) - min(all_ts)) if len(all_ts) > 1 else 0
result["total_span_s"] = round(total_span, 3)
# 真·流式判别：首末增量时间跨度应覆盖 mock 的流式时长（~7s），而非"完成瞬间一次性 dump"（跨度≈0）
result["PASS_realtime_streaming"] = (len(thought) > 3 and len(msg) > 3 and total_span > 3.0)
result["PASS_no_fragmentation"] = (len(set(e["mid"] for e in thought)) == 1 and len(set(e["mid"] for e in msg)) == 1)
print(json.dumps(result, ensure_ascii=False, indent=2))

# cleanup stub
for suf in (".json", ".jsonl"):
    p = os.path.join(os.path.dirname(__file__), "..", "app", "stub_chat", CID + suf)
    try:
        os.remove(p)
    except OSError:
        pass
