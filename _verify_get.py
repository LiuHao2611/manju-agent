"""用 API GET 验证 PUT /shots 后是否真写入"""
import json
import urllib.request

BASE = "http://127.0.0.1:8099"
PID = "f5230454-7742-4149-a78c-47369ef24b70"
SEG = "6f0c54b6-5d76-40f3-87a5-5c139996ff00"

# GET 该 segment
url = f"{BASE}/api/v1/projects/{PID}/segments/{SEG}"
try:
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=8) as r:
        data = json.loads(r.read())
        seg = data.get("data", {}).get("segment") or data.get("segment", {})
        shots = data.get("data", {}).get("shots") or data.get("shots", [])
        print(f"GET /segment 响应 keys: {list(data.keys())}")
        print(f"seg status: {seg.get('status')}, shot_count: {seg.get('shot_count')}")
        print(f"shots in response: {len(shots)}")
        for s in shots:
            print(f"  shot_id={s.get('shot_id','')[:8]}... index={s.get('index')}, desc={s.get('description', '')[:30]!r}, img_p={s.get('image_prompt','')[:30]!r}, vo={s.get('voiceover','')[:20]!r}")
except Exception as e:
    print(f"GET failed: {e}")
    if hasattr(e, 'read'):
        print(e.read().decode('utf-8', 'replace')[:300])
