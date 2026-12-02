"""验收：用户要求"输出 txt 文件"时，是否真的落盘 + 产物面板登记（tool_call edit）。
同时校验这条链路上的思考/正文仍是流式下发。
"""
import json, time, urllib.request, os, glob

urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

BASE = "http://127.0.0.1:8900"
CID = "fileout" + str(int(time.time()))
PROMPT = "请输出两组文生图提示词给我，最终输出txt文件给我。%d" % int(time.time() * 1000)


def post(method, prompt=None):
    params = {"sessionId": CID}
    if prompt is not None:
        params["prompt"] = [{"type": "text", "text": prompt}]
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    req = urllib.request.Request(BASE + "/_acp/" + CID, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


post("session/prompt", PROMPT)
time.sleep(0.1)

events = []
t0 = time.time()
req = urllib.request.Request(BASE + "/_acp/" + CID, headers={"Accept": "text/event-stream"})
with urllib.request.urlopen(req, timeout=150) as resp:
    for raw in resp:
        if time.time() - t0 > 140:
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
            break
        u = j.get("params", {}).get("update")
        if not u:
            continue
        st = u.get("sessionUpdate")
        if st == "tool_call":
            events.append({"t": round(time.time() - t0, 2), "kind": "tool_call",
                           "name": u.get("toolName"), "kind2": u.get("kind"),
                           "path": (u.get("rawInput") or {}).get("file_path")})
        elif st in ("agent_thought_chunk", "agent_message_chunk"):
            events.append({"t": round(time.time() - t0, 2), "kind": st,
                           "text": u.get("content", {}).get("text", "")})

thought = [e for e in events if e["kind"] == "agent_thought_chunk"]
msg = [e for e in events if e["kind"] == "agent_message_chunk"]
tools = [e for e in events if e["kind"] == "tool_call"]
allc = thought + msg
span = (max(e["t"] for e in allc) - min(e["t"] for e in allc)) if len(allc) > 1 else 0

ws = os.path.join(os.path.dirname(__file__), "..", "app", "stub_chat", CID, "workspace")
files = sorted(glob.glob(os.path.join(ws, "*")))

res = {
    "cid": CID,
    "thought_chunks": len(thought),
    "message_chunks": len(msg),
    "stream_span_s": round(span, 2),
    "tool_call_events": [{"name": t.get("name"), "kind": t.get("kind2"), "path": t.get("path")} for t in tools],
    "workspace_files": [os.path.basename(f) for f in files],
    "file_sizes": {os.path.basename(f): os.path.getsize(f) for f in files},
    "file_preview": (open(files[0], encoding="utf-8").read()[:120] if files else ""),
    "got_endTurn": any(e["kind"] == "endTurn" for e in events),
}
res["PASS_file_written"] = len(files) > 0
res["PASS_artifact_registered"] = len(tools) > 0
res["PASS_streaming"] = span > 3 and len(msg) > 5
print(json.dumps(res, ensure_ascii=False, indent=2))

import shutil
shutil.rmtree(ws, ignore_errors=True)
for suf in (".json", ".jsonl"):
    try:
        os.remove(os.path.join(os.path.dirname(__file__), "..", "app", "stub_chat", CID + suf))
    except OSError:
        pass
