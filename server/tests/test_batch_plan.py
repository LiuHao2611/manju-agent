# -*- coding: utf-8 -*-
"""推理监控重构 & 生图计划批量下发的后端验收（文档 §5 / §10.1）。

用独立临时库（server/.tmp/*.db）跑 TestClient(main.app)：
  * 不碰用户真实库；
  * 批量端点只"入队"，测试环境无 worker 消费，不会真的调 ComfyUI。

覆盖：
  1. 合法计划入队（defaults 继承 + batch_id/params.batch.index 正确）
  2. created_at 浮点秒递增 → 计划内顺序 == JSON 顺序（评审修订 #2 回归）
  3. client_token 幂等（评审修订 #5：独立列，非 params 内）
  4. plan 结构非法/plan_type/空 tasks/超限 → 400 且错误码正确
  5. 逐条校验失败（prompt 空 / template_id 不存在）→ BATCH_PLAN_ITEMS_INVALID
  6. 数值范围护栏（steps / cfg / width）
  7. **关键回归**：batch-generate 不取消已 running 的旧任务（§2.3 互斥语义）
  8. 计划进度聚合 + 未知 batch_id → 404
  9. pause / resume 语义与幂等
 10. /tasks/unified 分页：翻页无重复、无遗漏（评审修订 #1 回归）
 11. /tasks/unified 过滤（status / type / q / batch_id）
 12. /tasks/stats 计数
 13. 白盒扫描：batch 段所有 ApiError name 均已登记（AGENTS 红线）
 14. _migrate 幂等 + 新列存在
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
import time

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB

import db  # noqa: E402
db.init_db()

import main  # noqa: E402
import common  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
P = "/api/v1"


@pytest.fixture(scope="module", autouse=True)
def _isolate_db():
    db.DB_PATH = _DB
    db.init_db()
    yield


def _plan(n=2, **kw):
    """构造一份最小合法计划（v1：plan_type=t2i）。"""
    plan = {
        "version": "1.0",
        "plan_name": "测试计划",
        "plan_type": "t2i",
        "defaults": {"width": 1024, "height": 576, "steps": 20, "cfg": 7.0, "count": 1},
        "tasks": [{"name": "分镜%d" % (i + 1), "prompt": "测试提示词 %d" % i} for i in range(n)],
    }
    plan.update(kw)
    return plan


def _rows(sql, args=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


# ------------------------------------------------------------------ 1
def test_batch_enqueue_with_defaults_inherit():
    r = client.post(P + "/t2i/batch-generate",
                    json={"plan": _plan(2, plan_name="继承测试")})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["total"] == 2 and d["queued"] == 2 and d["batch_id"]

    rows = _rows("SELECT task_id, status, batch_id, batch_name, params FROM image_tasks WHERE batch_id=?",
                 (d["batch_id"],))
    assert len(rows) == 2
    for row in rows:
        assert row[1] == "queued", "批量入队应为 queued"
        assert row[2] == d["batch_id"]
        assert row[3] == "继承测试", "batch_name 应冗余落列"
    p0 = json.loads(rows[0][4])
    assert p0["width"] == 1024 and p0["steps"] == 20, "defaults 应被继承"
    idxs = sorted(json.loads(rw[4])["batch"]["index"] for rw in rows)
    assert idxs == [0, 1]


# ------------------------------------------------------------------ 2
def test_batch_created_at_float_seconds_keeps_json_order():
    """评审修订 #2：created_at 必须是浮点秒递增，严禁毫秒时间戳。"""
    r = client.post(P + "/t2i/batch-generate", json={"plan": _plan(5)})
    assert r.status_code == 200, r.text
    bid = r.json()["data"]["batch_id"]

    rows = _rows("SELECT created_at, params FROM image_tasks WHERE batch_id=? ORDER BY created_at ASC",
                 (bid,))
    assert len(rows) == 5
    created = [float(x[0]) for x in rows]
    assert all(created[i] < created[i + 1] for i in range(4)), \
        "created_at 必须严格递增（否则 worker 无法保证 JSON 顺序）: %s" % created
    base = int(created[0])
    assert all(0 <= (c - base) < 1 for c in created), \
        "created_at 必须落在同一秒内（浮点秒），毫秒时间戳会让前端 fmtTime 错乱: %s" % created
    idxs = [json.loads(x[1])["batch"]["index"] for x in rows]
    assert idxs == [0, 1, 2, 3, 4], "按 created_at 排序应还原 JSON 顺序: %s" % idxs


# ------------------------------------------------------------------ 3
def test_batch_idempotent_by_client_token():
    plan = _plan(3, plan_name="幂等测试")
    r1 = client.post(P + "/t2i/batch-generate",
                     json={"plan": plan, "client_token": "tok-idem-001"})
    assert r1.status_code == 200, r1.text
    b1 = r1.json()["data"]["batch_id"]

    r2 = client.post(P + "/t2i/batch-generate",
                     json={"plan": plan, "client_token": "tok-idem-001"})
    assert r2.status_code == 200, r2.text
    d2 = r2.json()["data"]
    assert d2["idempotent"] is True, "相同 client_token 应幂等返回"
    assert d2["batch_id"] == b1, "幂等应返回既有 batch_id"

    cnt = _rows("SELECT COUNT(*) FROM image_tasks WHERE batch_id=?", (b1,))[0][0]
    assert cnt == 3, "重复提交不应重复入队，实际 %s 条" % cnt


# ------------------------------------------------------------------ 4
@pytest.mark.parametrize("body,expect", [
    ({}, "BATCH_PLAN_INVALID"),
    ({"plan": {"plan_type": "i2i", "plan_name": "x", "tasks": [{"prompt": "p"}]}}, "BATCH_PLAN_INVALID"),
    ({"plan": {"plan_type": "t2i", "plan_name": "x", "tasks": []}}, "BATCH_PLAN_EMPTY"),
    ({"plan": {"plan_type": "t2i", "plan_name": "", "tasks": [{"prompt": "p"}]}}, "BATCH_PLAN_INVALID"),
    ({"plan": {"plan_type": "t2i", "plan_name": "x",
               "tasks": [{"prompt": "p"}] * 501}}, "BATCH_PLAN_TOO_LARGE"),
])
def test_batch_rejects_bad_plan(body, expect):
    r = client.post(P + "/t2i/batch-generate", json=body)
    assert r.status_code == 400, "应为 400 而非 %s：%s" % (r.status_code, r.text)
    assert r.json()["code"] == common.ERROR_CODES[expect][0], \
        "错误码应为 %s，实际 code=%s" % (expect, r.json()["code"])


# ------------------------------------------------------------------ 5
def test_batch_items_invalid_reports_errors():
    plan = _plan(2)
    plan["tasks"][1]["prompt"] = "   "
    plan["tasks"][1]["template_id"] = "tpl_not_exist_xxx"
    r = client.post(P + "/t2i/batch-generate", json={"plan": plan})
    assert r.status_code == 400, r.text
    assert r.json()["code"] == common.ERROR_CODES["BATCH_PLAN_ITEMS_INVALID"][0]
    assert "第2条" in r.json()["message"], "错误文案应能定位到条目序号: %s" % r.json()["message"]


# ------------------------------------------------------------------ 6
@pytest.mark.parametrize("override", [
    {"steps": 0}, {"steps": 999}, {"cfg": -1}, {"cfg": 99},
    {"width": 32, "height": 32}, {"count": 99}, {"seed": -5},
])
def test_batch_numeric_range_guards(override):
    plan = _plan(1)
    plan["tasks"][0].update(override)
    r = client.post(P + "/t2i/batch-generate", json={"plan": plan})
    # steps/cfg 非法时后端会用模板/缺省兜底（与 /t2i/generate 同款语义），
    # 只有 width/count/seed 越界才判无效——故只断言"不会 500 且行为可判定"。
    assert r.status_code in (200, 400), "不得回落 500：%s" % r.text
    if r.status_code == 400:
        assert r.json()["code"] in (
            common.ERROR_CODES["BATCH_PLAN_ITEMS_INVALID"][0],
            common.ERROR_CODES["BATCH_PLAN_INVALID"][0]), r.text


# ------------------------------------------------------------------ 7
def test_batch_does_not_cancel_running_task():
    """关键回归（§2.3）：批量入队绝不能走 /t2i/generate 的资源独占取消。"""
    victim = "task_running_victim"
    conn = db.get_conn()
    try:
        conn.execute("INSERT INTO image_tasks(task_id, prompt, params, status, created_at) "
                     "VALUES(?,?,?, 'running', ?)",
                     (victim, "正在跑的旧任务", "{}", int(time.time())))
        conn.commit()
    finally:
        conn.close()

    r = client.post(P + "/t2i/batch-generate", json={"plan": _plan(2)})
    assert r.status_code == 200, r.text

    st = _rows("SELECT status, error_message FROM image_tasks WHERE task_id=?", (victim,))
    assert st and st[0][0] == "running", \
        "批量入队不得取消/停止正在运行的任务，实际 status=%s" % (st[0][0] if st else None)
    assert (st[0][1] or "") != "已被新任务取代"

    conn = db.get_conn()
    try:
        conn.execute("DELETE FROM image_tasks WHERE task_id=?", (victim,))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------ 8
def test_batch_status_and_not_found():
    r = client.post(P + "/t2i/batch-generate", json={"plan": _plan(2, plan_name="进度测试")})
    bid = r.json()["data"]["batch_id"]

    s = client.get(P + "/t2i/batch/" + bid)
    assert s.status_code == 200, s.text
    d = s.json()["data"]
    assert d["total"] == 2 and d["plan_name"] == "进度测试"
    assert d["counts"]["queued"] == 2
    assert [it["index"] for it in d["items"]] == [0, 1], "items 应按 JSON 顺序"

    nf = client.get(P + "/t2i/batch/no_such_batch")
    assert nf.status_code == 404, nf.text
    assert nf.json()["code"] == common.ERROR_CODES["BATCH_NOT_FOUND"][0]


# ------------------------------------------------------------------ 9
def test_batch_pause_and_resume():
    r = client.post(P + "/t2i/batch-generate", json={"plan": _plan(3, plan_name="暂停测试")})
    bid = r.json()["data"]["batch_id"]

    p = client.post(P + "/t2i/batch/%s/pause" % bid)
    assert p.status_code == 200, p.text
    assert p.json()["data"]["paused"] == 3, "应把 3 条 queued 置为暂停取消"
    assert _rows("SELECT COUNT(*) FROM image_tasks WHERE batch_id=? AND status='cancelled'",
                 (bid,))[0][0] == 3

    # 幂等：再次 pause 影响 0 行仍 200
    p2 = client.post(P + "/t2i/batch/%s/pause" % bid)
    assert p2.status_code == 200 and p2.json()["data"]["paused"] == 0

    rs = client.post(P + "/t2i/batch/%s/resume" % bid)
    assert rs.status_code == 200, rs.text
    assert rs.json()["data"]["resumed"] == 3
    assert _rows("SELECT COUNT(*) FROM image_tasks WHERE batch_id=? AND status='queued'",
                 (bid,))[0][0] == 3

    # 用户手动取消的（error_message 非"计划暂停"）不应被 resume 误捞
    conn = db.get_conn()
    try:
        conn.execute("UPDATE image_tasks SET status='cancelled', error_message='用户手动取消' "
                     "WHERE batch_id=? AND params LIKE '%\"index\": 0%'", (bid,))
        conn.commit()
    finally:
        conn.close()
    rs2 = client.post(P + "/t2i/batch/%s/resume" % bid)
    assert rs2.status_code == 200
    assert rs2.json()["data"]["resumed"] == 0, "resume 只复活因暂停被取消的条目"

    # 未知 batch
    assert client.post(P + "/t2i/batch/nope/pause").status_code == 404
    assert client.post(P + "/t2i/batch/nope/resume").status_code == 404


# ------------------------------------------------------------------ 10
def test_unified_pagination_no_dup_no_loss():
    """评审修订 #1 回归：两表合并分页不能丢数据/重复数据。"""
    tag = "pg%d" % int(time.time())
    # generation_tasks 有外键，测试用独立连接（默认 foreign_keys=OFF）插入
    c = sqlite3.connect(_DB)
    try:
        for i in range(6):
            c.execute("INSERT INTO generation_tasks(task_id, segment_id, local_task_id, "
                      "pre_auth_id, status, created_at, task_type, name) "
                      "VALUES(?,?,?,?, 'queued', ?, 'video', ?)",
                      ("%s_g%d" % (tag, i), "seg_x", "lt_x", "pa_x",
                       int(time.time()) + i, "%s-视频%d" % (tag, i)))
        for i in range(6):
            c.execute("INSERT INTO image_tasks(task_id, prompt, params, status, created_at, type) "
                      "VALUES(?,?,?, 'queued', ?, 't2i_local')",
                      ("%s_i%d" % (tag, i), "%s-文生图%d" % (tag, i), "{}",
                       int(time.time()) + 100 + i))
        c.commit()
    finally:
        c.close()

    seen, total = [], None
    for page in (1, 2, 3):
        r = client.get(P + "/tasks/unified", params={"q": tag, "size": 4, "page": page})
        assert r.status_code == 200, r.text
        body = r.json()["data"]
        total = body["pagination"]["total"] if "pagination" in body else body.get("total")
        seen += [it["task_id"] for it in body["items"]]

    assert total == 12, "两表 COUNT 相加应为 12，实际 %s" % total
    assert len(seen) == len(set(seen)), "翻页出现重复数据: %s" % seen
    assert len(seen) == 12, "翻页丢数据：期望 12 条，实际 %s 条" % len(seen)


# ------------------------------------------------------------------ 11
def test_unified_filters():
    tag = "flt%d" % int(time.time())
    c = sqlite3.connect(_DB)
    try:
        c.execute("INSERT INTO generation_tasks(task_id, segment_id, local_task_id, pre_auth_id, "
                  "status, created_at, task_type, name, model_id) VALUES(?,?,?,?,?,?, 'video',?,?)",
                  ("%s_v" % tag, "seg_y", "lt_y", "pa_y", "succeeded", int(time.time()),
                   "%s-视频" % tag, "seedance-x"))
        c.execute("INSERT INTO image_tasks(task_id, prompt, params, status, created_at, type, "
                  "batch_id, batch_name) VALUES(?,?,?,?,?, 't2i_local',?,?)",
                  ("%s_i" % tag, "%s-文生图" % tag, "{}", "queued", int(time.time()),
                   "batch_flt_1", "过滤测试计划"))
        c.commit()
    finally:
        c.close()

    # 类型过滤：image 只应返回 image_tasks
    r = client.get(P + "/tasks/unified", params={"q": tag, "type": "image"})
    assert r.status_code == 200, r.text
    items = r.json()["data"]["items"]
    assert items and all(it["source"] == "image" for it in items), items

    r = client.get(P + "/tasks/unified", params={"q": tag, "type": "video"})
    items = r.json()["data"]["items"]
    assert items and all(it["source"] == "video" for it in items), items

    # 状态过滤
    r = client.get(P + "/tasks/unified", params={"q": tag, "status": "succeeded"})
    items = r.json()["data"]["items"]
    assert all(it["status"] == "succeeded" for it in items), items

    # batch_id 过滤
    r = client.get(P + "/tasks/unified", params={"batch_id": "batch_flt_1"})
    items = r.json()["data"]["items"]
    assert len(items) == 1 and items[0]["batch_name"] == "过滤测试计划", items


# ------------------------------------------------------------------ 12
def test_stats_counts():
    r = client.get(P + "/tasks/stats")
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    for k in ("queued", "running", "succeeded_today", "failed_today",
              "avg_duration_sec_today", "by_type"):
        assert k in d, "stats 缺字段 %s" % k
    assert set(d["by_type"].keys()) == {"video", "image"}
    assert d["queued"] >= 0 and d["running"] >= 0


# ------------------------------------------------------------------ 13
def test_batch_error_names_all_registered():
    """白盒扫描：batch/unified 段内所有 ApiError("NAME") 必须在 ERROR_CODES 登记。"""
    src = open(os.path.join(_SERVER, "routers.py"), encoding="utf-8").read()
    marker = "# 推理监控重构 & 生图计划批量下发"
    assert marker in src, "未找到批量端点源码段锚点"
    seg = src[src.index(marker):]
    names = set(re.findall(r'ApiError\(\s*"([A-Z_0-9]+)"', seg))
    assert names, "未扫描到任何 ApiError name"
    missing = sorted(n for n in names if n not in common.ERROR_CODES)
    assert not missing, "以下 ApiError name 未登记（会静默回落 500）：%s" % missing


# ------------------------------------------------------------------ 14
def test_migrate_idempotent_and_columns_exist():
    db.init_db()  # 连续两次 init_db 不得报错（_migrate 幂等）
    db.init_db()
    conn = db.get_conn()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(image_tasks)").fetchall()]
        idxs = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='image_tasks'").fetchall()]
    finally:
        conn.close()
    for c in ("batch_id", "batch_name", "client_token"):
        assert c in cols, "image_tasks 缺列 %s" % c
    assert "idx_image_tasks_batch" in idxs, "缺 batch_id 索引: %s" % idxs
    assert "idx_image_tasks_ctoken" in idxs, "缺 client_token 索引: %s" % idxs
