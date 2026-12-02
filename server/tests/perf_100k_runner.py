# -*- coding: utf-8 -*-
"""M1-4 检索性能压测：10 万级词条检索 p95 < 100ms。

由 tests/test_creative_acceptance_m1.py::test_m1_4_perf_100k_under_100ms 以子进程调用。

要点：
  * 用**临时 DB**（系统临时目录），绝不动用户真实库 server/_work_snapshot.db；
  * 通过 MANJU_DB_PATH 指向临时库后再 import server.creative.dictionary；
  * 灌 10 万条合成词条 → build_index() → 200 次查询计时；
  * 断言 p95 < 100ms，失败即非零退出（机器判定）。
"""
import os
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
N_TAGS = 100000
N_QUERY = 200


def main():
    tmpdir = tempfile.mkdtemp(prefix="manju_perf_")
    db = os.path.join(tmpdir, "perf.db")
    os.environ["MANJU_DB_PATH"] = db
    sys.path.insert(0, SERVER)

    try:
        from db import get_conn
        from creative.dictionary import ensure_tables, build_index, search_dictionary

        conn0 = get_conn()
        try:
            ensure_tables(conn0)
        finally:
            conn0.close()

        # 灌 10 万条合成词条
        cats = ["材质", "光影", "构图", "服饰", "天气", "情绪", "场景", "妆容"]
        t0 = time.time()
        conn = sqlite3.connect(db)
        random.seed(42)
        rows = []
        for i in range(N_TAGS):
            zh = "合成词%05d" % i
            en = "synthetic tag %05d" % i
            rows.append(("tag_%06d" % i, zh, en, cats[i % len(cats)], "压测域", "内置",
                         1.0, 0, 0, "", "active", time.time()))
        conn.executemany(
            "INSERT OR REPLACE INTO dictionary_tags "
            "(tag_id,zh,en,category,group_name,source,weight,is_hot,is_neg,note,status,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        conn.close()
        print("seeded %d tags in %.1fs" % (N_TAGS, time.time() - t0))

        t0 = time.time()
        build_index()
        print("build_index in %.1fs" % (time.time() - t0))

        # 查询词：混合精确 / 前缀 / 子串
        qs = []
        for i in range(N_QUERY):
            r = i % 4
            n = random.randint(0, N_TAGS - 1)
            if r == 0:
                qs.append("合成词%05d" % n)
            elif r == 1:
                qs.append("合成词%03d" % (n % 1000))
            elif r == 2:
                qs.append("%05d" % n)
            else:
                qs.append("光影")

        lat = []
        for q in qs:
            t = time.time()
            search_dictionary(q, "", 8, "")
            lat.append((time.time() - t) * 1000)

        lat_sorted = sorted(lat)
        p50 = statistics.median(lat)
        p95 = lat_sorted[int(len(lat_sorted) * 0.95)]
        p99 = lat_sorted[int(len(lat_sorted) * 0.99)]
        print("QUERIES=%d  p50=%.2fms  p95=%.2fms  p99=%.2fms  max=%.2fms"
              % (len(lat), p50, p95, p99, lat_sorted[-1]))

        if p95 >= 100:
            print("PERF_FAIL: p95 %.2fms >= 100ms" % p95)
            return 1
        print("PERF_OK: p95 %.2fms < 100ms" % p95)
        return 0
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
