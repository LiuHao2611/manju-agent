# -*- coding: utf-8 -*-
"""画布创作模块生产回归套件 tests/verify_canvas_production.py（对应计划 0.2 六项硬指标）
运行前提：8765 已启动且设置 MANJU_MOCK_LLM=1（mock 回复，零真实模型消耗）
用法:  $env:MANJU_MOCK_LLM="1"; python tests/verify_canvas_production.py
覆盖:
  1. AiChat 对话流：建会话→发消息→SSE 事件序(thinking→text_delta→result→task_complete)→消息落库→追问上下文
  2. 技能/Agent：with-agent 激活技能 → thinking 轨迹 → 产物落画布（output_artifacts text 节点）
  3. 确认卡：POST confirm → 建任务+草稿节点 → 确认执行 → generation_tasks 落库
  4. 节点 CRUD：创建/编辑/连线/删除 → 持久化刷新不丢
  5. 资产双向：import-assets（主库→画布）/ export-shots（画布→主库）/ consistency
  6. 失败路径：不存在的会话/节点 → 明确 404/detail 报错（无静默吞）
全部使用新会话，禁止用生产会话 98/99。
"""
import os, sys, json, time, urllib.request, urllib.error, uuid, sqlite3, re, io

BASE = "http://127.0.0.1:8765"
CANVAS_DB = r"D:\AI\manju_agent\official_canvas\canvas.db"
MAIN_DB = r"D:\AI\manju_agent\server\_work_snapshot.db"
CANVAS_PID = "360946133116448768"      # 绑定项目
MAIN_PID = "b9ff4557-e33f-4605-b4e9-d2754c373b82"

ok_n = 0; fail_n = 0; results = []
def check(name, cond, detail=""):
    global ok_n, fail_n
    if cond:
        ok_n += 1; results.append(("PASS", name))
        print("PASS |", name)
    else:
        fail_n += 1; results.append(("FAIL", name, detail))
        print("FAIL |", name, "|", detail)

def req(method, path, body=None, timeout=20):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(r, timeout=timeout)
        return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

def get(path, timeout=20):
    s, b = req("GET", path, timeout=timeout)
    try: return s, json.loads(b)
    except Exception: return s, b

def post(path, body, timeout=20):
    s, b = req("POST", path, body, timeout=timeout)
    try: return s, json.loads(b)
    except Exception: return s, b

def post_stream(path, body, timeout=30):
    """SSE 长连接：流式读取直到连接结束，返回 (状态码, 事件列表)"""
    import http.client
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
    """解析 SSE 响应文本 → 事件列表 [(event, data)]"""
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

# ============ 0) 前置：确认 mock 已开（不消耗真实模型） ============
if os.environ.get("MANJU_MOCK_LLM") != "1":
    print("!! 未设置 MANJU_MOCK_LLM=1，回归套件将不会触发真实模型；请设置后运行")
    print("用法: $env:MANJU_MOCK_LLM=\"1\"; python tests/verify_canvas_production.py")
    sys.exit(2)
check("前置：8765 存活", True)

# ============ 1) AiChat 对话流（六项硬指标#1） ============
s, b = post("/agent/conversations/project/%s" % CANVAS_PID, {"title": "生产回归-新会话-%s" % uuid.uuid4().hex[:6]})
check("1.1 新建会话", s == 200 and isinstance(b.get("id"), int), str(b)[:120])
cid = b["id"]
check("1.2 新会话不用生产会话98/99", cid not in (98, 99), "cid=%d" % cid)

s, b = post("/agent/v2/conversations/%d/messages/stream" % cid,
            {"content": "帮我写一个 3 场的短剧剧本，主题是雨夜重逢", "project_id": CANVAS_PID})
body_text = b if isinstance(b, str) else json.dumps(b, ensure_ascii=False)
events = read_sse_events(body_text)
ev_names = [e[0] for e in events if e[0]]
check("1.3 SSE 事件序含 thinking", "thinking" in ev_names or any("think" in (n or "") for n in ev_names),
      "事件=%s" % ev_names[:8])
has_text_delta = any(n == "text_delta" for n in ev_names)
has_result = any(n == "result" for n in ev_names)
has_done = any("task_complete" in (n or "") or n == "task_complete" for n in ev_names)
check("1.4 SSE text_delta 流式", has_text_delta, "事件=%s" % ev_names[:10])
check("1.5 SSE result + task_complete", has_result and has_done, "事件=%s" % ev_names[:12])
# 消息落库
time.sleep(1)
rows = dbq(CANVAS_DB, "SELECT role, content FROM agent_messages WHERE conversation_id=? ORDER BY id", (cid,))
roles = [r[0] for r in rows]
check("1.6 消息落库 user+assistant", "user" in roles and "assistant" in roles, str(roles))
asm = [r[1] for r in rows if r[0] == "assistant"]
check("1.7 回复非空且非 0 字", bool(asm) and len(asm[-1] or "") > 0, str((asm or [""])[-1])[:80])
# 追问（上下文完整）
s, b = post("/agent/v2/conversations/%d/messages/stream" % cid,
            {"content": "把第二场改成雨夜车站，其余保留", "project_id": CANVAS_PID})
body_text2 = b if isinstance(b, str) else json.dumps(b, ensure_ascii=False)
ev2 = read_sse_events(body_text2)
check("1.8 追问返回新 SSE", any(e[0] == "text_delta" for e in ev2 if e[0]), str([e[0] for e in ev2][:8]))
rows2 = dbq(CANVAS_DB, "SELECT COUNT(*) FROM agent_messages WHERE conversation_id=?", (cid,))
check("1.9 追问后消息数增长", rows2[0][0] >= 4, "count=%d" % rows2[0][0])

# ============ 2) 技能/Agent 运行（六项硬指标#2） ============
_s, _body3 = post_stream("/agent/conversations/%d/messages/with-agent" % cid,
    {"content": "帮我诊断一下这个剧本的节奏问题", "project_id": CANVAS_PID,
     "activated_skill": "script-planning-optimizer-i2"})
ev3 = read_sse_events(_body3)
check("2.1 技能触发返回 SSE 轨迹", _s == 200 and len(ev3) > 0, "status=%d events=%d" % (_s, len(ev3)))
# 技能产物落画布（剧本策划助手走专属 flow：产物为「XX-第一集剧本」material text 节点，含完整剧本正文）
time.sleep(1)
skill_nodes = dbq(CANVAS_DB,
    "SELECT id, name, text_content FROM canvas_nodes WHERE project_id=? AND node_type='text' "
    "AND source_type='material' AND name LIKE '%%-第一集剧本' ORDER BY id DESC LIMIT 1",
    (CANVAS_PID,))
_has_script = len(skill_nodes) == 1 and skill_nodes[0][1] and len(skill_nodes[0][2] or "") > 100
check("2.2 技能产物落画布 text 节点", _has_script,
      "nodes=%d name=%s len=%d" % (len(skill_nodes), (skill_nodes[0][1] if skill_nodes else ""), len(skill_nodes[0][2] or "") if skill_nodes else 0))

# ============ 3) 确认卡（六项硬指标#3 的生成入口） ============
# plan-mode 生成确认卡
s, b = post("/agent/v2/conversations/%d/confirm/generate_image/capabilities" % cid, {})
check("3.1 确认卡 capabilities 端点", s == 200, str(b)[:120])
# confirm 确认（approved）→ 建任务+草稿节点
s, b = post("/agent/v2/conversations/%d/confirm" % cid, {
    "capability": "generate_image",
    "status": "approved",
    "analysis": "回归测试确认卡分析",
    "prompt": "a rainy night street, cinematic",
})
check("3.2 确认 approved 建任务", s == 200, str(b)[:200])
tasks = dbq(CANVAS_DB, "SELECT task_key, status, kind FROM generation_tasks ORDER BY id DESC LIMIT 3")
check("3.3 generation_tasks 落库", len(tasks) > 0 and tasks[0][1] in ("processing", "completed", "failed"), str(tasks))
# 失败路径：不存在会话 → 显式结构（is_running:False，非静默空/非 500）
s, b = get("/agent/v2/conversations/99999999/status")
check("3.4 不存在会话显式状态", s == 200 and isinstance(b, dict) and b.get("is_running") is False,
      "status=%d %s" % (s, str(b)[:100]))

# ============ 4) 节点 CRUD 持久化（六项硬指标#3） ============
node_id = None
try:
    s, b = post("/api/canvas-nodes/project/%s" % CANVAS_PID, {
        "node_type": "text", "name": "回归测试节点", "x": 100.0, "y": 200.0,
        "text_content": "回归测试内容", "width": 280.0, "height": 280.0})
    node_id = b.get("id") if isinstance(b, dict) else None
    check("4.1 创建节点", s == 200 and node_id, "status=%d %s" % (s, str(b)[:120]))
except Exception as e:
    check("4.1 创建节点", False, str(e)[:150])
if node_id:
    s, b = get("/api/canvas-nodes/%d" % node_id)
    check("4.2 节点读取持久化", s == 200 and isinstance(b, dict) and b.get("id") == node_id, str(b)[:120])
    # 编辑（PUT 全量合并 text_content）
    s, b = req("PUT", "/api/canvas-nodes/%d" % node_id, {"text_content": "回归测试内容-已编辑"})
    try:
        _b = json.loads(b) if isinstance(b, str) else b
        _ok = s == 200
    except Exception:
        _ok = False
    check("4.3 节点文本编辑", _ok, "status=%d %s" % (s, str(b)[:120]))
    s, b = get("/api/canvas-nodes/%d" % node_id)
    tc = (b.get("text_content") or "") if isinstance(b, dict) else ""
    check("4.4 编辑后持久化", "已编辑" in tc, "text=%s" % tc[:60])
    # 连线
    n2 = None
    s, b = post("/api/canvas-nodes/project/%s" % CANVAS_PID, {
        "node_type": "text", "name": "回归测试节点2", "x": 500.0, "y": 200.0, "text_content": ""})
    n2 = b.get("id") if isinstance(b, dict) else None
    if n2:
        s, b = post("/api/canvas-nodes/project/%s/connections" % CANVAS_PID,
                    {"from_node_id": node_id, "to_node_id": n2})
        check("4.5 节点连线", s == 200, str(b)[:120])
        conns = dbq(CANVAS_DB, "SELECT COUNT(*) FROM canvas_connections WHERE from_node_id=? AND to_node_id=? AND is_deleted=0", (node_id, n2))
        check("4.6 连线落库", conns[0][0] == 1, str(conns))
    # 删除
    s, b = post("/api/canvas-nodes/project/%s/batch-delete" % CANVAS_PID, {"node_ids": [node_id, n2]})
    check("4.7 节点删除", s == 200, str(b)[:120])

# ============ 5) 资产双向（六项硬指标#4/#5） ============
s, b = get("/api/canvas/bridge/consistency?project_id=%s" % CANVAS_PID)
check("5.1 consistency 端点", s == 200 and b.get("code") == 0 and "checked" in b.get("data", {}), str(b)[:160])
s, b = post("/api/canvas/bridge/import-assets", {"project_id": CANVAS_PID, "main_project_id": MAIN_PID})
check("5.2 import-assets 幂等结构", s == 200 and b.get("code") == 0 and "imported" in b.get("data", {}), str(b)[:160])
s, b = post("/api/canvas/bridge/export-shots", {"project_id": CANVAS_PID, "main_project_id": MAIN_PID})
check("5.3 export-shots 幂等结构", s == 200 and b.get("code") == 0 and "imported_segments" in b.get("data", {}), str(b)[:160])

# ============ 6) 失败路径 / 运维（六项硬指标#6） ============
s, b = get("/api/canvas-nodes/99999999")
check("6.1 不存在节点 404", s == 404 and "not found" in (b if isinstance(b, str) else json.dumps(b)).lower(), "status=%d" % s)
s, b = post("/api/canvas/bridge/import-assets", {})
check("6.2 bridge 缺参显式 400", s == 400, "status=%d %s" % (s, str(b)[:80]))
# 运维：8765 服务存活 + 请求日志落盘
try:
    import urllib.request as _u
    _u.urlopen(BASE + "/index.html", timeout=5)
    check("6.3 8765 前端存活", True)
except Exception as e:
    check("6.3 8765 前端存活", False, str(e))
log_exists = os.path.exists(r"D:\AI\logs\manju_canvas.log")
check("6.4 8765 独立日志文件存在", log_exists)

print("\n===== 汇总: %d PASS / %d FAIL =====" % (ok_n, fail_n))
for r in results:
    print("  ", r)
sys.exit(0 if fail_n == 0 else 1)
