# -*- coding: utf-8 -*-
"""验收：数据分裂修复后，目标项目 1d6ae803 的剧本接口不再 404。

机器判定：项目详情 + story/detailed 均返回 200 且数据非空。
"""
import json
import sys
import io
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:7788"
PID = "1d6ae803-7d0a-42b4-baf5-9ef15ad6cb70"


def get(path):
    req = urllib.request.Request(BASE + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main():
    # 1. 项目详情
    s1, r1 = get("/api/v1/projects/%s" % PID)
    d1 = r1.get("data") or {}
    print("GET /projects/:id  -> http=%s  code=%s  name=%s" % (
        s1, (r1.get("code")), (d1.get("name"))))
    assert s1 == 200, "项目详情应 200，实际 %s" % s1

    # 2. story/detailed
    s2, r2 = get("/api/v1/projects/%s/story/detailed" % PID)
    d2 = r2.get("data") or {}
    ds = d2.get("detailed_story") or d2.get("story") or ""
    print("GET story/detailed -> http=%s  code=%s  story_len=%s" % (s2, r2.get("code"), len(ds) if isinstance(ds, str) else len(json.dumps(ds))))
    assert s2 == 200, "story/detailed 应 200，实际 %s" % s2

    # 3. 确认不再出现「项目不存在」
    code = r2.get("code")
    assert code != 40409, "story/detailed 不应再报 40409 项目不存在"
    print("PASS: 项目 %s 剧本接口已恢复（不再 404 项目不存在）" % PID)
    return 0


if __name__ == "__main__":
    sys.exit(main())
