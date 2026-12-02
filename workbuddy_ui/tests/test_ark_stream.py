"""Probe the real ark Responses API streaming format (stream:true).
Prints raw SSE event names + first slice of each data JSON so we can see which
events carry reasoning deltas vs answer deltas. Tiny prompt to keep it cheap.
"""
import json, os, urllib.request

cfg = json.load(open(os.path.join(os.path.dirname(__file__), "..", "stub_data", "ark_config.json"), encoding="utf-8"))
endpoint = cfg.get("endpoint")
key = cfg.get("api_key")
model = cfg.get("model")
body = {
    "model": model,
    "stream": True,
    "input": [{"type": "message", "role": "user",
               "content": [{"type": "input_text", "text": "只回复一句话：你好。"}]}],
}
req = urllib.request.Request(endpoint, data=json.dumps(body).encode(), method="POST",
                             headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                      "Accept": "text/event-stream"})
print("POST", endpoint, "model=", model, flush=True)
seen = {}
count = 0
with urllib.request.urlopen(req, timeout=90) as resp:
    ctype = resp.headers.get("Content-Type")
    print("Content-Type:", ctype, flush=True)
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\n")
        if not line:
            continue
        if line.startswith("event:"):
            ev = line[6:].strip()
            seen[ev] = seen.get(ev, 0) + 1
            print("EVENT:", ev, flush=True)
        elif line.startswith("data:"):
            d = line[5:].strip()
            if d == "[DONE]":
                print("DATA: [DONE]", flush=True); break
            try:
                j = json.loads(d)
                t = j.get("type") or ""
                # show delta if present
                snippet = json.dumps(j, ensure_ascii=False)[:220]
                print("  DATA:", snippet, flush=True)
            except Exception:
                print("  DATA(raw):", d[:160], flush=True)
            count += 1
            if count > 400:
                print("...truncated", flush=True); break
print("\n=== EVENT COUNTS ===", json.dumps(seen, ensure_ascii=False), flush=True)
