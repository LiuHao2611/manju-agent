# -*- coding: utf-8 -*-
"""创意工坊·词库层（M1-1 检索 / M1-2 入库查重）单元测试。

依据《灵感创作模块·开发手册（面向 WorkBuddy）》§4 M1-1 / M1-2 验收标准：
  1. 表建立 + 字段齐全 + 灌库幂等；
  2. 检索命中且 en 正确、top_k 硬上限、status 非 active 不返回；
  3. 返回**精炼格式**（不带 note 等元数据，控 token）；
  4. 同义词去重（同组只出 1-2 个标准词）；
  5. 个人星标优先（复用既有 creative_word_favorites 表）；
  6. 10 万级词条（造数）下检索 <100ms、top_k 恒定；
  7. 入库四字段必填（数据完整性铁律）+ 查重阈值。

回归防护（2026-09-09 实测修复的两个真 bug）：
  · 单字 / 词库未登录复合词召回为空（只建 bigram 倒排导致）；
  · 纯英文查询误召回中文词条（"rainy" 的 unigram "a" 命中 "A字裙"）。
"""
import os
import sys
import time
import importlib

import pytest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """临时库隔离（不碰真实库）+ 重建模块（清内存索引单例）。"""
    db_file = str(tmp_path / "dict_test.db")
    monkeypatch.setenv("MANJU_DB_PATH", db_file)
    monkeypatch.chdir(SERVER)
    sys.path.insert(0, SERVER)
    for mod in ("db", "_creative_extras", "creative", "creative.dictionary"):
        if mod in sys.modules:
            del sys.modules[mod]
    db = importlib.import_module("db")
    db.init_db()                       # 内含 _ensure_creative_dictionary 首次灌库
    dic = importlib.import_module("creative.dictionary")
    extras = importlib.import_module("_creative_extras")
    yield db, dic, extras
    sys.path.remove(SERVER)


def _active_count(conn):
    return conn.execute(
        "SELECT COUNT(*) AS c FROM dictionary_tags WHERE status='active'").fetchone()["c"]


# ----------------------------------------------------------------------
# 1. 建表 + 灌库幂等
# ----------------------------------------------------------------------
def test_table_created_with_expected_columns(env):
    db, dic, _ = env
    conn = db.get_conn()
    try:
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(dictionary_tags)").fetchall()]
    finally:
        conn.close()
    for c in ("tag_id", "zh", "en", "category", "group_name",
              "source", "weight", "status", "created_at"):
        assert c in cols, "缺列: " + c


def test_seed_loads_all_lexicon_and_is_idempotent(env):
    db, dic, _ = env
    seed = dic._load_lexicon_seed()
    assert len(seed) == 1494, "前端静态词库应解析出 1494 条，实际 %d" % len(seed)

    conn = db.get_conn()
    try:
        total = _active_count(conn)
        # 1494 条里有 15 条 (zh,en) 跨域重复，被唯一索引去重 → 入库 1479
        assert total == 1479, "首次灌库应入库 1479 条（1494-15 重复），实际 %d" % total

        again = dic.seed_from_lexicon(conn)
        assert again["inserted"] == 0, "二次灌库必须幂等（inserted=0）"
        assert again["total"] == total, "二次灌库不得改变总数"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 2. 检索正确性
# ----------------------------------------------------------------------
def test_search_hits_with_correct_en(env):
    db, dic, _ = env
    conn = db.get_conn()
    try:
        res = dic.search_dictionary("雨天", top_k=5, conn=conn)
    finally:
        conn.close()
    assert res, "搜『雨天』必须有结果"
    top = res[0]
    assert top["zh"] == "雨天"
    assert top["en"] == "rainy", "en 应正确，实际 %r" % top["en"]
    assert top["category"] == "天气"
    assert top["hit_score"] > 0


def test_top_k_hard_cap(env):
    db, dic, _ = env
    conn = db.get_conn()
    try:
        for k in (1, 3, 8, 50, 999):
            res = dic.search_dictionary("光", top_k=k, conn=conn)
            assert len(res) <= min(k, 50), "top_k 硬上限失效: k=%d 返回 %d" % (k, len(res))
    finally:
        conn.close()


def test_inactive_tag_is_not_returned(env):
    db, dic, _ = env
    conn = db.get_conn()
    try:
        dic.upsert_tag(conn, zh="测试未激活词", en="inactive probe tag",
                       category="测试", source="手动", status="审核中")
        dic.invalidate()
        res = dic.search_dictionary("测试未激活词", top_k=5, conn=conn)
        assert all(r["zh"] != "测试未激活词" for r in res), \
            "status≠active 的词条不得返回，实际 %r" % res

        conn.execute(
            "UPDATE dictionary_tags SET status='active' WHERE zh='测试未激活词'")
        conn.commit()
        dic.invalidate()
        res2 = dic.search_dictionary("测试未激活词", top_k=5, conn=conn)
        assert any(r["zh"] == "测试未激活词" for r in res2), \
            "置为 active 后应可检索到，实际 %r" % [r["zh"] for r in res2]
    finally:
        conn.close()


def test_refined_format_has_no_metadata(env):
    """【必须】返回精炼格式，不携带 note/示例等元数据（控 token）。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        res = dic.search_dictionary("玻璃", top_k=3, conn=conn)
    finally:
        conn.close()
    assert res
    allowed = {"tag_id", "zh", "en", "category", "hit_score", "is_starred"}
    for it in res:
        assert set(it.keys()) == allowed, "返回字段必须恰好是精炼格式，实际 %r" % sorted(it)


# ----------------------------------------------------------------------
# 3. 回归：两个真 bug
# ----------------------------------------------------------------------
def test_single_char_query_recalls(env):
    """回归：只建 bigram 倒排时，单字查询『雨』召回集为空。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        res = dic.search_dictionary("雨", top_k=8, conn=conn)
    finally:
        conn.close()
    assert res, "单字查询『雨』必须有结果（回归 bigram-only 索引缺陷）"
    zhs = [r["zh"] for r in res]
    assert any("雨" in z for z in zhs), "结果应含带『雨』的词条，实际 %r" % zhs


def test_unlisted_compound_query_recalls_related(env):
    """回归：词库无『雨夜』词条时，应召回语义相关词（雨天/夜晚），而非空。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        exact = conn.execute(
            "SELECT COUNT(*) c FROM dictionary_tags WHERE zh='雨夜'").fetchone()["c"]
        res = dic.search_dictionary("雨夜", top_k=8, conn=conn)
    finally:
        conn.close()
    assert exact == 0, "本用例前提：词库中不应存在『雨夜』"
    assert res, "未登录复合词『雨夜』应召回相关词（雨天/夜晚），而不是空结果"


def test_ascii_query_does_not_false_match_cjk(env):
    """回归：纯英文查询 'rainy' 曾误召回中文词条『A字裙』（unigram 'a' 命中）。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        res = dic.search_dictionary("rainy", top_k=8, conn=conn)
    finally:
        conn.close()
    assert res, "『rainy』应命中 en=rainy 的词条"
    for it in res:
        assert "雨" in it["zh"] or it["en"] == "rainy", \
            "纯英文查询不得召回无关中文词条，实际混入 %r" % it


# ----------------------------------------------------------------------
# 4. 同义词去重 / 星标优先
# ----------------------------------------------------------------------
def test_synonym_group_dedup(env):
    """手册：同义词组『雨夜/雨夜中/夜雨』只出 1-2 个标准词。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        for zh, en in (("雨夜", "rainy night"), ("夜雨", "night rain"),
                       ("雨夜中", "in the rainy night")):
            dic.upsert_tag(conn, zh=zh, en=en, category="天气", source="手动")
        dic.invalidate()
        res = dic.search_dictionary("雨夜", top_k=8, conn=conn)
    finally:
        conn.close()
    assert res
    group = {"雨夜", "夜雨", "雨夜中"}
    hit = [r for r in res if r["zh"] in group]
    assert len(hit) <= 2, "同义词组最多出 2 个标准词，实际 %d：%r" % (len(hit), hit)


def test_starred_tag_is_flagged_and_prioritized(env):
    """个人星标优先（复用既有 creative_word_favorites，不新建收藏表）。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO creative_word_favorites (fav_id, zh, en, group_name)"
            " VALUES (?,?,?,?)", ("fav_test", "深夜", "late night", "时段光"))
        conn.commit()
        dic.invalidate()
        res = dic.search_dictionary("夜", top_k=8, conn=conn)
    finally:
        conn.close()
    starred = [r for r in res if r["is_starred"]]
    assert starred, "星标词条应出现在结果中"
    assert starred[0]["zh"] == "深夜", "星标词条『深夜』应排在前面，实际 %r" % [r["zh"] for r in res]
    assert starred[0]["hit_score"] > res[-1]["hit_score"], "星标应获得加权"


# ----------------------------------------------------------------------
# 5. 性能：10 万级造数
# ----------------------------------------------------------------------
def test_large_scale_performance_100k(env):
    """手册验收：10 万级词条下检索 <100ms 且 top_k=8 恒定。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        rows = []
        for i in range(100000):
            rows.append((
                "tag_bulk_%d" % i,
                "压测词条%d" % i,
                "stress tag %d" % i,
                "压测域", "压测域", "内置", 1.0, 0, 0, "", "active",
            ))
        conn.executemany(
            """INSERT OR IGNORE INTO dictionary_tags
               (tag_id, zh, en, category, group_name, source,
                weight, is_hot, is_neg, note, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""", rows)
        conn.commit()

        t0 = time.time()
        dic.build_index(conn)
        build_ms = (time.time() - t0) * 1000

        # 多次采样取中位数：单次计时会被机器负载干扰，中位数才反映真实量级
        samples, res = [], None
        for _ in range(5):
            t0 = time.time()
            res = dic.search_dictionary("压测词条12345", top_k=8, conn=conn)
            samples.append((time.time() - t0) * 1000)
        samples.sort()
        search_ms = samples[len(samples) // 2]
        print("\n[perf] 100k build=%.0fms search_samples=%s median=%.1fms"
              % (build_ms, [round(x, 1) for x in samples], search_ms))
    finally:
        conn.close()

    assert len(res) == 8, "10 万级下 top_k=8 应恒定返回 8 条，实际 %d" % len(res)
    # 索引构建允许 15s（一次性），检索必须 <100ms（手册硬指标）
    assert build_ms < 15000, "索引构建过慢: %.0fms" % build_ms
    assert search_ms < 100, "10 万级检索应 <100ms，实际 %.1fms" % search_ms


# ----------------------------------------------------------------------
# 6. M1-2：数据完整性 + 查重
# ----------------------------------------------------------------------
def test_upsert_requires_four_fields(env):
    """手册：入库四字段必填 zh/en/category/source（数据完整性）。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        ok_full = dic.upsert_tag(conn, zh="新词条甲", en="new tag alpha",
                                 category="测试", source="创作发现")
        assert ok_full
        for kwargs, miss in (
            ({"zh": "新词条乙", "en": "b", "category": "c"}, "source"),
            ({"zh": "新词条丙", "en": "d", "source": "手动"}, "category"),
            ({"zh": "新词条丁", "category": "c", "source": "手动"}, "en"),
            ({"zh": "", "en": "e", "category": "c", "source": "手动"}, "zh"),
        ):
            with pytest.raises(ValueError) as ei:
                dic.upsert_tag(conn, **kwargs)
            assert miss in str(ei.value) or "必填" in str(ei.value)
    finally:
        conn.close()


def test_upsert_is_idempotent_by_zh_en(env):
    db, dic, _ = env
    conn = db.get_conn()
    try:
        a = dic.upsert_tag(conn, zh="幂等词", en="idempotent", category="测试", source="手动")
        b = dic.upsert_tag(conn, zh="幂等词", en="idempotent", category="测试2", source="手动")
        assert a == b, "同 (zh,en) 应更新而非新增"
        n = conn.execute(
            "SELECT COUNT(*) c FROM dictionary_tags WHERE zh='幂等词'").fetchone()["c"]
        assert n == 1, "同 (zh,en) 只应有一条，实际 %d" % n
    finally:
        conn.close()


def test_find_similar_threshold(env):
    """手册：查重相似度 ≥0.9 → 导演预审应建议驳回。"""
    db, dic, _ = env
    conn = db.get_conn()
    try:
        dup = dic.find_similar(conn, "雨天", "", threshold=0.9)
        assert dup, "与已有词条『雨天』完全相同的词应被查重命中"
        assert dup[0][1] >= 0.9

        none = dic.find_similar(conn, "完全不相关的奇怪词条xyz", "", threshold=0.9)
        assert none == [], "无关词条不应命中查重，实际 %r" % none
    finally:
        conn.close()


# ----------------------------------------------------------------------
# 7. 端点层（经 _creative_extras 注册的 FastAPI 路由）
# ----------------------------------------------------------------------
def _make_client(extras):
    """构造挂好全部 /creative/* 端点的测试客户端（含 ApiError 处理器）。"""
    from fastapi import FastAPI, APIRouter, Request
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from common import ApiError, envelope

    app = FastAPI()

    # 与 server/main.py 一致的 ApiError 处理器：保证 4xx 以 HTTP 状态码返回，
    # 而不是被 TestClient 当成未处理异常抛出。
    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.http_status,
                            content=envelope(exc.code, None, exc.message, ""))

    router = APIRouter(prefix="/api/v1")
    extras.register(router)
    app.include_router(router)
    return TestClient(app), router


def test_endpoints_registered_and_queryable(env):
    """端点必须真实挂上（防止只写逻辑不挂路由）+ 错误走 raise 而非 ok 包错误。"""
    db, dic, extras = env
    client, router = _make_client(extras)

    # 注册断言看 router.routes（include_router 后 app.routes 的 path 会被重写为 ''）
    paths = {getattr(r, "path", "") for r in router.routes}
    for p in ("/api/v1/creative/dictionary/search",
              "/api/v1/creative/dictionary/stats",
              "/api/v1/creative/dictionary/reload",
              "/api/v1/creative/dictionary/upsert",
              "/api/v1/creative/dictionary/similar"):
        assert p in paths, "端点未注册: " + p

    r = client.post("/api/v1/creative/dictionary/search", json={"query": "雨天", "top_k": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0, body
    assert body["data"]["count"] <= 3
    assert body["data"]["items"][0]["en"] == "rainy"

    # 缺 query → 400 且 envelope.code 与 HTTP 一致（禁止 ok 包错误）
    r2 = client.post("/api/v1/creative/dictionary/search", json={})
    assert r2.status_code == 400, "缺参应 400，实际 %d" % r2.status_code

    r3 = client.get("/api/v1/creative/dictionary/stats")
    assert r3.status_code == 200 and r3.json()["data"]["groups"] == 21


# ----------------------------------------------------------------------
# 8. M1-2：审核闭环（导演预审 → 用户审定 → 入正式词库）
# ----------------------------------------------------------------------
def _submit(client, zh, en="", source="manual", group_name="测试域"):
    r = client.post("/api/v1/creative/lex/submit",
                    json={"zh": zh, "en": en, "source": source, "group_name": group_name})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_precheck_rejects_duplicate(env):
    """手册：查重相似度 ≥0.9 → 导演预审直接『建议驳回』。"""
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "雨天", "rainy")          # 已存在于 1479 条内置词库
    assert d["director_verdict"] == "建议驳回", d
    assert "重复" in d["director_note"], d


def test_precheck_rejects_garbage(env):
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "###$$$")
    assert d["director_verdict"] == "建议驳回", d

    d2 = _submit(client, "这是一个非常非常非常长的非标准词条描述句子用来触发长度超限规则")
    assert d2["director_verdict"] == "建议驳回", d2


def test_precheck_pending_when_en_missing(env):
    """缺 en → 待定（数据完整性：四字段不全不能过审入正式库）。"""
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "旗袍女子回眸")
    assert d["director_verdict"] == "待定", d
    assert "英文" in d["director_note"], d


def test_precheck_passes_normal_tag(env):
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "旗袍女子回眸", "cheongsam woman looking back")
    assert d["director_verdict"] == "建议通过", d


def test_approve_enters_official_dictionary(env):
    """审核通过（approve）→ 入 dictionary_tags 且立即可检索。"""
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "青石板路", "bluestone path")
    pid = d["pending_id"]

    r = client.post("/api/v1/creative/lex/review",
                    json={"pending_id": pid, "action": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "approved"

    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM dictionary_tags WHERE zh='青石板路'").fetchone()
        assert row, "审核通过后必须进入正式词库 dictionary_tags"
        assert row["en"] == "bluestone path"
        assert row["source"] == "manual", "应带来源标记，实际 %r" % row["source"]
    finally:
        conn.close()

    dic.invalidate()
    conn = db.get_conn()
    try:
        res = dic.search_dictionary("青石板路", top_k=3, conn=conn)
    finally:
        conn.close()
    assert res and res[0]["zh"] == "青石板路", "通过后应立即可检索，实际 %r" % res


def test_approve_blocked_when_en_missing(env):
    """数据完整性铁律：缺 en 的词条不得静默入正式词库，必须 400 拦截。"""
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "无英文词条")
    r = client.post("/api/v1/creative/lex/review",
                    json={"pending_id": d["pending_id"], "action": "approve"})
    assert r.status_code == 400, "缺 en 过审应 400 拦截，实际 %d %s" % (r.status_code, r.text)
    assert "英文" in r.json()["message"], r.text

    conn = db.get_conn()
    try:
        n = conn.execute(
            "SELECT COUNT(*) c FROM dictionary_tags WHERE zh='无英文词条'").fetchone()["c"]
        assert n == 0, "被拦截后不得写入正式词库"
    finally:
        conn.close()


def test_personal_action_does_not_enter_official(env):
    """『仅入我的词库』→ 进 personal 表，不进正式词库。"""
    db, dic, extras = env
    client, _ = _make_client(extras)
    d = _submit(client, "仅个人词条", "personal only tag")
    r = client.post("/api/v1/creative/lex/review",
                    json={"pending_id": d["pending_id"], "action": "personal"})
    assert r.status_code == 200, r.text
    conn = db.get_conn()
    try:
        n = conn.execute(
            "SELECT COUNT(*) c FROM dictionary_tags WHERE zh='仅个人词条'").fetchone()["c"]
        assert n == 0, "personal 动作不应写入正式词库"
        p = conn.execute(
            "SELECT COUNT(*) c FROM creative_lexicon_personal WHERE zh='仅个人词条'"
        ).fetchone()["c"]
        assert p == 1, "personal 动作应写入 creative_lexicon_personal"
    finally:
        conn.close()
