# -*- coding: utf-8 -*-
"""完整 E2E：创建项目 -> 分镜(含提示词) -> 生成片段视频 -> 合成成片。
修正 task 真实结构 data.task.{status,progress,result_url}。
"""
import json, urllib.request, urllib.error, sys, time, os, uuid, shutil

BASE = "http://127.0.0.1:7788/api/v1"
HOST = "http://127.0.0.1:7788"

def req(method, path, body=None):
    url = BASE + path
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method,
              headers={"Content-Type": "application/json"} if data else {}), timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"_error": True, "status": e.code, "body": e.read().decode("utf-8")[:1200]}
    except Exception as e:
        return {"_error": True, "status": 0, "body": str(e)[:800]}

def check(label, resp):
    if resp.get("_error"):
        print(f"FAIL {label}: HTTP {resp['status']} {resp['body']}"); sys.exit(1)
    if resp.get("code") not in (0, None):
        print(f"FAIL {label}: code={resp.get('code')} msg={resp.get('message')}"); sys.exit(1)
    print(f"OK   {label}"); return resp.get("data", {})

def get_task(task_id):
    d = req("GET", f"/tasks/{task_id}")
    if d.get("_error"): return None, d
    inner = d.get("data", {})
    return inner.get("task", inner), d

def poll(task_id, label, timeout=1500):
    print(f"=== poll {label} ({task_id}) ===")
    t = 0; last = ""
    while t < (timeout or 5400):
        task, d = get_task(task_id)
        if task is None:
            print("  poll err:", d); time.sleep(5); t += 5; continue
        st = task.get("status"); prog = task.get("progress")
        line = f"  [{t}s] {label} status={st} progress={prog}"
        if line != last:
            print(line); last = line
        if st == "succeeded": return task
        if st == "failed":
            print("TASK FAILED:", json.dumps(task, ensure_ascii=False)[:1500]); sys.exit(1)
        time.sleep(5); t += 5
    print("TIMEOUT polling", label); sys.exit(1)

def verify_video(rel_url, label):
    if not rel_url:
        print("NO video url for", label); sys.exit(1)
    url = rel_url if rel_url.startswith("http") else HOST + rel_url
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=180) as r, \
             open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f"_verify_{label}.mp4"), "wb") as f:
            shutil.copyfileobj(r, f)
        sz = os.path.getsize(f.name)
        print(f"  {label} OK -> {f.name} ({sz} bytes)")
        return True
    except Exception as e:
        print(f"  {label} verify error: {e}"); sys.exit(1)

print("STEP health"); check("health", req("GET", "/health"))

print("STEP create project")
d = check("create project", req("POST", "/projects", {"name": "E2E自动短剧2", "project_type": "short_drama", "ratio": "16:9", "resolution": "480p"}))
pid = d["project"]["project_id"]; print("  pid=", pid)

print("STEP create segment")
d = check("create segment", req("POST", f"/projects/{pid}/segments", {"title": "第一幕", "duration": 12, "resolution": "480p", "ratio": "16:9", "audio_enabled": 0, "asset_humanize": 0, "return_last_frame": 0}))
sid = d["segment"]["segment_id"]; print("  sid=", sid)

print("STEP put shots (with prompts)")
shots = [
    {"shot_id": "s1", "index": 1, "duration": 3, "content": "主角走进客厅", "image_prompt": "A young man walking into a cozy living room, daytime, cinematic lighting, photorealistic", "location": "室内", "time": "白天", "shot_type": "full", "camera_movement": "static", "camera_angle": "eye_level", "focal_length": "35mm", "action": "走路", "character": "阿杰", "props": "钥匙"},
    {"shot_id": "s2", "index": 2, "duration": 3, "content": "特写手中的钥匙", "image_prompt": "Close-up of a metal key held in a hand, soft warm light, photorealistic", "location": "室内", "time": "白天", "shot_type": "close_up", "camera_movement": "static", "camera_angle": "eye_level", "focal_length": "50mm", "action": "拿取", "character": "阿杰", "props": "钥匙"},
    {"shot_id": "s3", "index": 3, "duration": 3, "content": "门口出现黑影", "image_prompt": "A dark mysterious shadow silhouette at a doorway at night, horror atmosphere, cinematic", "location": "门口", "time": "夜晚", "shot_type": "medium", "camera_movement": "pan", "camera_angle": "low_angle", "focal_length": "35mm", "action": "出现", "character": "黑影", "props": "无"},
    {"shot_id": "s4", "index": 4, "duration": 3, "content": "主角回头张望", "image_prompt": "A man turning his head back with a surprised expression, indoor night, tense mood, photorealistic", "location": "室内", "time": "夜晚", "shot_type": "medium_close", "camera_movement": "static", "camera_angle": "eye_level", "focal_length": "85mm", "action": "回头", "character": "阿杰", "props": "无"},
]
d = check("put shots", req("PUT", f"/projects/{pid}/segments/{sid}/shots", {"shots": shots}))
print("  shots=", len(d.get("shots", [])))

print("STEP create assets")
ra = check("role asset", req("POST", "/assets", {"name": "阿杰", "type": "role", "tags": ["主角", "现代"]}))
sa = check("scene asset", req("POST", "/assets", {"name": "客厅", "type": "scene", "tags": ["室内"]}))
raid = ra["asset"]["asset_id"]; said = sa["asset"]["asset_id"]

print("STEP put asset_refs")
check("asset_refs", req("PUT", f"/projects/{pid}/segments/{sid}/asset-refs", {"asset_refs": [
    {"asset_id": raid, "asset_type": "role", "stage_id": "latest", "used_in": "shot"},
    {"asset_id": said, "asset_type": "scene", "stage_id": "latest", "used_in": "shot"},
]}))

print("STEP estimate (segment)")
e = check("estimate seg", req("GET", f"/user/points?operation=estimate&duration=12&resolution=480p&audio=0&model_id=seedance-2.0-mini"))
amt = e.get("estimated_credits") or 2000

print("STEP preauth (segment)")
pa = check("preauth seg", req("POST", "/points/pre-auth", {"amount": amt, "operation_type": "segment_generate", "idempotency_key": str(uuid.uuid4())}))
pre_seg = pa["pre_auth_id"]

print("STEP generate segment -> VIDEO")
g = check("generate", req("POST", f"/projects/{pid}/segments/{sid}/generate", {"pre_auth_id": pre_seg, "params": {"duration": 12, "resolution": "480p", "audio": 0, "model_id": "seedance-2.0-mini", "asset_humanize": 0, "return_last_frame": 0, "seed": -1}}))
tid = g["task_id"]
gtask = poll(tid, "segment-generate", 7200)
vurl = gtask.get("result_url")
print("  segment video_url=", vurl)
verify_video(vurl, "segment")

print("STEP P5 synthesize -> FILM")
e2 = req("GET", f"/user/points?operation=estimate&operation_type=project_synthesize&duration=12&resolution=480p&audio=0&model_id=seedance-2.0-mini")
if e2.get("_error") or e2.get("code") not in (0, None):
    amt2 = 5000; print("  estimate-synth unavailable, use fixed amount")
else:
    amt2 = e2.get("data", {}).get("estimated_credits") or 5000
pa2 = req("POST", "/points/pre-auth", {"amount": amt2, "operation_type": "project_synthesize", "idempotency_key": str(uuid.uuid4())})
if pa2.get("_error") or pa2.get("code") not in (0, None):
    print("FAIL preauth synth:", pa2); sys.exit(1)
pre_synth = pa2.get("data", {}).get("pre_auth_id")
s = req("POST", "/synthesize", {"project_id": pid, "pre_auth_id": pre_synth, "options": {"resolution": "480p", "audio": 0}})
print("  synthesize resp:", json.dumps(s, ensure_ascii=False)[:500])
sdata = s.get("data", s)
stask = sdata.get("task", sdata)
stid = stask.get("task_id") or sdata.get("task_id")
print("  synth task_id=", stid)
if stid:
    sd = poll(stid, "synthesize", 7200)
    svurl = sd.get("result_url")
    print("  film video_url=", svurl)
    if svurl:
        verify_video(svurl, "film")

print("\n=== E2E BUSINESS DONE: project=%s segment=%s ===" % (pid, sid))
