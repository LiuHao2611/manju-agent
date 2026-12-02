"""Real end-to-end streaming test against the actual ark model.
No exact-text assertion (model output varies); asserts:
  - message deltas arrive incrementally (span over time, not one dump)
  - thought deltas (reasoning) also stream, if model emits them
  - chunk messageIds are constant per type (no fragmentation)
"""
import json, time, urllib.request, os

BASE = "http://127.0.0.1:8900"
CID = "realstream" + str(int(time.time()))
PROMPT = "请写一段约150字的春天散文，不要标题，直接写正文。%d" % int(time.time() * 1000)


def post(method, prompt=None):
    params = {"sessionId": CID}
    if prompt is not None:
        params["prompt"] = [{"type": "text", "text": prompt}]
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    req = urllib.request.Request(BASE + "/_acp/" + CID, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


print("POST resp:", post("session/prompt", PROMPT)[:120])
time.sleep(0.15)

events = []
t0 = time.time()
req = urllib.request.Request(BASE + "/_acp/" + CID, headers={"Accept": "text/event-stream"})
with urllib.request.urlopen(req, timeout=90) as resp:
    for raw in resp:
        if time.time() - t0 > 80:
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
            events.append({"t": round(time.time() - t0, 2), "kind": "endTurn"})
            continue
        u = j.get("params", {}).get("update")
        if not u:
            continue
        st = u.get("sessionUpdate")
        if st in ("agent_thought_chunk", "agent_message_chunk"):
            events.append({"t": round(time.time() - t0, 2), "kind": st,
                           "text": u.get("content", {}).get("text", ""),
                           "mid": u.get("messageId", "")})

thought = [e for e in events if e["kind"] == "agent_thought_chunk"]
msg = [e for e in events if e["kind"] == "agent_message_chunk"]
allc = thought + msg
span = (max(e["t"] for e in allc) - min(e["t"] for e in allc)) if len(allc) > 1 else 0
res = {
    "thought_chunks": len(thought),
    "message_chunks": len(msg),
    "total_span_s": round(span, 2),
    "reasoning_preview": "".join(e["text"] for e in thought)[:80],
    "answer_preview": "".join(e["text"] for e in msg)[:80],
    "thought_messageIds": sorted(set(e["mid"] for e in thought)),
    "message_messageIds": sorted(set(e["mid"] for e in msg)),
    "got_endTurn": any(e["kind"] == "endTurn" for e in events),
}
res["PASS_realtime"] = (len(msg) > 5 and span > 1.5)
res["PASS_no_fragmentation"] = (len(set(e["mid"] for e in msg)) == 1 and (len(thought) == 0 or len(set(e["mid"] for e in thought)) == 1))
print(json.dumps(res, ensure_ascii=False, indent=2))

for suf in (".json", ".jsonl"):
    try:
        os.remove(os.path.join(os.path.dirname(__file__), "..", "app", "stub_chat", CID + suf))
    except OSError:
        pass
