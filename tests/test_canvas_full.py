# -*- coding: utf-8 -*-
"""画布创作模块 · 全流程全量测试（2026-09-25）
真实 LLM 对话（验证真实工作流）+ 协议全量 + 节点 CRUD + 资产双向 bridge + 失败路径 + 运维。
全部使用新会话，禁止用生产会话 98/99。真实对话走 8765 生产模式（无 mock）。
"""
import os, sys, json, time, uuid, sqlite3, urllib.request, urllib.error, http.client, urllib.parse

BASE = "http://127.0.0.1:8765"
CANVAS_DB = r"D:\AI\manju_agent\official_canvas\canvas.db"
MAIN_DB = r"D:\AI\manju_agent\server\_work_snapshot.db"
CANVAS_PID = "360946133116448768"
MAIN_PID = "b9ff4557-e33f-4605-b4e9-d2754c373b82"
T0 = time.time()

ok_n = 0; fail_n = 0; results = []
def check(name, cond, detail=""):
    global ok_n, fail_n
    if cond:
        ok_n += 1; results.append(("PASS", name))
        print("PASS | %s | %.1fs" % (name, time.time() - T0))
    else:
        fail_n += 1; results.append(("FAIL", name, detail))
        print("FAIL | %s | %s | %.1fs" % (name, detail, time.time() - T0))

def req(method, path, body=None, timeout=25):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(r, timeout=timeout)
        return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

def get(path, timeout=25):
    s, b = req("GET", path, timeout=timeout)
    try: return s, json.loads(b)
    except Exception: return s, b

def post(path, body, timeout=25):
    s, b = req("POST", path, body, timeout=timeout)
    try: return s, json.loads(b)
    except Exception: return s, b

def post_stream(path, body, timeout=180):
    """SSE 长连接：流式逐行读直到连接结束（真实 LLM 长文本可 >20s，不设整包超时）"""
    u = urllib.parse.urlparse(BASE + path)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    conn.request("POST", u.path + (("?" + u.query) if u.query else ""),
                 body=json.dumps(body).encode("utf-8"),
                 headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    status = resp.status
    chunks = []
    while True:
        line = resp.readline()
        if not line:
            break
        chunks.append(line.decode("utf-8", "replace"))
    conn.close()
    return status, "".join(chunks)

def read_sse_events(text):
    events = []
    cur = None
    for line in text.splitlines():
        if line.startswith("event:"):
            cur = line[6:].strip()
        elif line.startswith("data:"):
            events.append((cur, line[5:].strip()))
    return events

def dbq(db, sql, args=()):
    c = sqlite3.connect(db)
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()

print("=" * 60)
print("画布创作模块 · 全流程全量测试开始  %s" % time.strftime("%H:%M:%S"))
print("=" * 60)

# ========== A. 服务健康 ==========
for p, name in ((8765, "画布后端"), (8099, "前端"), (7788, "主后端"), (8188, "ComfyUI")):
    import subprocess
    r = subprocess.run(["powershell", "-Command",
        "$c=Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue; if($c){'1'}else{'0'}" % p],
        capture_output=True, text=True)
    check("A.%d %s(%d) 存活" % (p - 8764, name, p), "1" in r.stdout)
s, b = get("/index.html", timeout=10)
check("A.5 8765 前端 index.html", s == 200, "status=%d" % s)
s, b = get("/api/projects/%s" % CANVAS_PID, timeout=10)
check("A.6 画布项目可读", s == 200, "status=%d" % s)

# ========== B. AiChat 真实对话流（真实 LLM） ==========
s, b = post("/agent/conversations/project/%s" % CANVAS_PID,
            {"title": "全流程测试-会话-%s" % uuid.uuid4().hex[:6]})
cid = b.get("id") if isinstance(b, dict) else None
check("B.1 新建会话", s == 200 and isinstance(cid, int), "s=%d %s" % (s, str(b)[:100]))
check("B.2 新会话非生产会话98/99", cid not in (98, 99), "cid=%d" % (cid or 0))

# 真实对话（短消息，验证真实 thinking/流式/落库）
if cid:
    _s, _b = post_stream("/agent/v2/conversations/%d/messages/stream" % cid,
        {"content": "用一句话介绍什么是分镜脚本", "project_id": CANVAS_PID})
    evs = read_sse_events(_b)
    names = [e[0] for e in evs]
    check("B.3 真实对话 SSE 200", _s == 200, "status=%d events=%d" % (_s, len(evs)))
    check("B.4 thinking 事件", "thinking_reset" in names or "progress" in names, str(names[:6]))
    check("B.5 text_delta 流式", "text_delta" in names, str(names[:10]))
    check("B.6 result + task_complete", "result" in names and "task_complete" in names, str(names[:12]))
    time.sleep(1)
    rows = dbq(CANVAS_DB, "SELECT role, content FROM agent_messages WHERE conversation_id=? ORDER BY id", (cid,))
    asm = [r[1] for r in rows if r[0] == "assistant" and r[1]]
    check("B.7 真实消息落库", len(asm) >= 1, "assistant_msgs=%d" % len(asm))
    check("B.8 回复非 0 字", bool(asm) and len(asm[-1]) > 0, "len=%d" % len(asm[-1] or ""))

    # 追问（上下文）
    _s2, _b2 = post_stream("/agent/v2/conversations/%d/messages/stream" % cid,
        {"content": "那分镜脚本和故事板有什么区别？", "project_id": CANVAS_PID})
    evs2 = read_sse_events(_b2)
    check("B.9 追问真实 SSE", _s2 == 200 and "text_delta" in [e[0] for e in evs2], "status=%d" % _s2)
    rows2 = dbq(CANVAS_DB, "SELECT COUNT(*) FROM agent_messages WHERE conversation_id=?", (cid,))
    check("B.10 追问后消息数增长", rows2[0][0] >= 4, "count=%d" % rows2[0][0])

# ========== C. 技能/Agent（真实 LLM） ==========
if cid:
    _s3, _b3 = post_stream("/agent/conversations/%d/messages/with-agent" % cid,
        {"content": "帮我写一个1分钟的短剧剧本，主题是雨夜重逢，先给大纲即可",
         "project_id": CANVAS_PID, "activated_skill": "script-planning-optimizer-i2"})
    evs3 = read_sse_events(_b3)
    check("C.1 技能触发 SSE", _s3 == 200 and len(evs3) > 0, "status=%d events=%d" % (_s3, len(evs3)))
    time.sleep(2)
    sn = dbq(CANVAS_DB,
        "SELECT id,name,LENGTH(text_content) FROM canvas_nodes WHERE project_id=? AND node_type='text' "
        "AND source_type='material' AND name LIKE '%-第一集剧本' ORDER BY id DESC LIMIT 1", (CANVAS_PID,))
    check("C.2 技能产物落画布", len(sn) == 1 and sn[0][1] and (sn[0][2] or 0) > 100,
          "name=%s len=%s" % (sn[0][1] if sn else "", sn[0][2] if sn else 0))

# ========== D. 确认卡 / 生成任务 ==========
s, b = post("/agent/v2/conversations/%d/confirm/generate_image/capabilities" % cid, {})
check("D.1 capabilities 端点", s == 200, str(b)[:100])
s, b = post("/agent/v2/conversations/%d/confirm" % cid, {
    "capability": "generate_image", "status": "approved",
    "analysis": "全流程测试确认卡", "prompt": "a rainy night street, cinematic, wide shot"})
check("D.2 confirm approved", s == 200, str(b)[:150])
tasks = dbq(CANVAS_DB, "SELECT task_key, status, kind FROM generation_tasks ORDER BY id DESC LIMIT 3")
check("D.3 generation_tasks 落库", len(tasks) > 0 and tasks[0][1] in ("processing", "completed", "failed"), str(tasks))

# ========== E. 节点 CRUD 全量 ==========
n1 = n2 = None
s, b = post("/api/canvas-nodes/project/%s" % CANVAS_PID, {
    "node_type": "text", "name": "全流程测试节点A", "x": 120.0, "y": 220.0,
    "text_content": "测试内容A", "width": 280.0, "height": 280.0})
n1 = b.get("id") if isinstance(b, dict) else None
check("E.1 创建节点", s == 200 and n1, "s=%d %s" % (s, str(b)[:100]))
if n1:
    s, b = get("/api/canvas-nodes/%d" % n1)
    check("E.2 节点读取", s == 200 and b.get("id") == n1, str(b)[:80])
    s, b = req("PUT", "/api/canvas-nodes/%d" % n1, {"text_content": "测试内容A-已编辑"})
    check("E.3 节点编辑 PUT", s == 200, "s=%d" % s)
    s, b = get("/api/canvas-nodes/%d" % n1)
    check("E.4 编辑持久化", "已编辑" in (b.get("text_content") or "") if isinstance(b, dict) else False, str(b)[:60])
    s, b = post("/api/canvas-nodes/project/%s" % CANVAS_PID, {
        "node_type": "text", "name": "全流程测试节点B", "x": 520.0, "y": 220.0, "text_content": ""})
    n2 = b.get("id") if isinstance(b, dict) else None
    if n2:
        s, b = post("/api/canvas-nodes/project/%s/connections" % CANVAS_PID,
                    {"from_node_id": n1, "to_node_id": n2})
        check("E.5 节点连线", s == 200, str(b)[:80])
        cc = dbq(CANVAS_DB, "SELECT COUNT(*) FROM canvas_connections WHERE from_node_id=? AND to_node_id=? AND is_deleted=0", (n1, n2))
        check("E.6 连线落库", cc[0][0] == 1, str(cc))
    # 分组测试
    s, b = post("/api/canvas-nodes/project/%s" % CANVAS_PID, {
        "node_type": "group", "name": "全流程测试分组", "x": 100.0, "y": 300.0,
        "child_node_ids": [n1, n2] if n2 else [n1]})
    gn = b.get("id") if isinstance(b, dict) else None
    check("E.7 分组节点", s == 200 and gn, str(b)[:80])
    # 复制测试
    s, b = post("/api/canvas-nodes/project/%s/duplicate" % CANVAS_PID, {"node_ids": [n1]})
    check("E.8 节点复制", s == 200, str(b)[:80])
    # 删除
    s, b = post("/api/canvas-nodes/project/%s/batch-delete" % CANVAS_PID, {"node_ids": [n1, n2] if n2 else [n1]})
    check("E.9 节点删除", s == 200, str(b)[:80])

# ========== F. 资产双向 bridge ==========
s, b = get("/api/canvas/bridge/consistency?project_id=%s" % CANVAS_PID)
check("F.1 consistency", s == 200 and b.get("code") == 0 and "checked" in b.get("data", {}), str(b)[:120])
s, b = post("/api/canvas/bridge/import-assets", {"project_id": CANVAS_PID, "main_project_id": MAIN_PID})
d1 = b.get("data", {}) if isinstance(b, dict) else {}
check("F.2 import-assets", s == 200 and b.get("code") == 0 and "imported" in d1, "imported=%s skipped=%s" % (d1.get("imported"), d1.get("skipped")))
s, b = post("/api/canvas/bridge/export-shots", {"project_id": CANVAS_PID, "main_project_id": MAIN_PID})
d2 = b.get("data", {}) if isinstance(b, dict) else {}
check("F.3 export-shots", s == 200 and b.get("code") == 0 and "imported_segments" in d2, str(d2)[:120])
# 幂等（重复调用不重复增长）
s1, b1 = post("/api/canvas/bridge/import-assets", {"project_id": CANVAS_PID, "main_project_id": MAIN_PID})
d1b = b1.get("data", {}) if isinstance(b1, dict) else {}
check("F.4 import-assets 幂等", d1b.get("imported", 0) == 0, "imported=%s" % d1b.get("imported"))

# ========== G. 失败路径 ==========
s, b = get("/api/canvas-nodes/99999999")
check("G.1 不存在节点 404", s == 404, "status=%d" % s)
s, b = post("/api/canvas/bridge/import-assets", {})
check("G.2 bridge 缺参 400", s == 400, "status=%d" % s)
s, b = get("/agent/v2/conversations/99999999/status")
check("G.3 不存在会话显式状态", s == 200 and isinstance(b, dict) and b.get("is_running") is False, str(b)[:60])

# ========== H. 运维 ==========
check("H.1 8765 独立日志存在", os.path.exists(r"D:\AI\logs\manju_canvas.log"))
check("H.2 备份脚本存在", os.path.exists(r"D:\AI\manju_agent\tools\backup_canvas.py"))
check("H.3 回归套件存在", os.path.exists(r"D:\AI\manju_agent\tests\verify_canvas_production.py"))
import glob
baks = glob.glob(r"D:\AI\backups\canvas_*.zip")
check("H.4 备份产物存在", len(baks) >= 1, str(baks[:2]))

print("\n" + "=" * 60)
print("汇总: %d PASS / %d FAIL  (总耗时 %.0fs)" % (ok_n, fail_n, time.time() - T0))
for r in results:
    print("  ", r[0], "|", r[1] if len(r) > 1 else "")
sys.exit(0 if fail_n == 0 else 1)
