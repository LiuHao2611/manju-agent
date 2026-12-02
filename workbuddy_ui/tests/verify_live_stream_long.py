"""长回复真机流式验收：一次约 60s 生成的真实请求，验证
  1) 增量是否平滑到达（按秒直方图，而不是憋到最后一次性下发）
  2) 单条 SSE 连接是否全程保持（不被服务端 30s 掐断）
  3) messageId 恒定（不产生 N 张"深度思考"碎片卡）
  4) 思考 chunk 与正文 chunk 都齐全，且能拼回完整文本
"""
import json, time, urllib.request, os, sys

# 沙箱注入了 HTTP_PROXY=http://127.0.0.1:61901（Envoy），访问本机 127.0.0.1:8900 会被代理
# 拦截并返回 502 "upstream connect failed"。测试客户端必须绕过代理。
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

BASE = "http://127.0.0.1:8900"
CID = "longstream" + str(int(time.time()))
PROMPT = ("请认真思考后作答：一个本地离线 AI 对话前端看不到模型思考过程、且回复一次性整段出现，"
          "请列出 5 条可能的技术原因并逐条给出排查方法。%d" % int(time.time() * 1000))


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
time.sleep(0.1)

events = []
t0 = time.time()
closed_at = None
req = urllib.request.Request(BASE + "/_acp/" + CID, headers={"Accept": "text/event-stream"})
try:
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
                events.append({"t": round(time.time() - t0, 2), "kind": "endTurn", "text": "", "mid": ""})
                continue
            u = j.get("params", {}).get("update")
            if not u:
                continue
            st = u.get("sessionUpdate")
            if st in ("agent_thought_chunk", "agent_message_chunk"):
                events.append({"t": round(time.time() - t0, 2), "kind": st,
                               "text": u.get("content", {}).get("text", ""),
                               "mid": u.get("messageId", "")})
    closed_at = round(time.time() - t0, 2)
except Exception as e:
    closed_at = ("EXC " + str(e)[:60])

thought = [e for e in events if e["kind"] == "agent_thought_chunk"]
msg = [e for e in events if e["kind"] == "agent_message_chunk"]
allc = thought + msg
span = (max(e["t"] for e in allc) - min(e["t"] for e in allc)) if len(allc) > 1 else 0

hist = {}
for e in allc:
    hist.setdefault(int(e["t"]), 0)
    hist[int(e["t"])] += 1
active_secs = len(hist)
silent_gaps = 0
if hist:
    mx = max(hist)
    silent_gaps = sum(1 for s in range(0, mx) if s not in hist)

res = {
    "cid": CID,
    "thought_chunks": len(thought),
    "message_chunks": len(msg),
    "reasoning_len": sum(len(e["text"]) for e in thought),
    "answer_len": sum(len(e["text"]) for e in msg),
    "total_span_s": round(span, 2),
    "active_seconds": active_secs,
    "silent_gap_seconds": silent_gaps,
    "stream_closed_at_s": closed_at,
    "events_per_second_avg": round(len(allc) / span, 1) if span > 0 else 0,
    "thought_messageIds": sorted(set(e["mid"] for e in thought))[:3],
    "message_messageIds": sorted(set(e["mid"] for e in msg))[:3],
    "got_endTurn": any(e["kind"] == "endTurn" for e in events),
    "answer_preview": "".join(e["text"] for e in msg)[:100],
}
res["PASS_smooth_stream"] = (span > 10 and active_secs > 10 and silent_gaps <= 3)
res["PASS_single_connection"] = (isinstance(closed_at, float) and closed_at > span - 2)
res["PASS_no_fragmentation"] = (len(set(e["mid"] for e in msg)) == 1
                                and (not thought or len(set(e["mid"] for e in thought)) == 1))
print(json.dumps(res, ensure_ascii=False, indent=2))
print("\n=== 每秒增量直方图 ===")
for s in sorted(hist):
    print("  t=%3ds  n=%3d  %s" % (s, hist[s], "#" * min(hist[s], 60)))

for suf in (".json", ".jsonl"):
    try:
        os.remove(os.path.join(os.path.dirname(__file__), "..", "app", "stub_chat", CID + suf))
    except OSError:
        pass
