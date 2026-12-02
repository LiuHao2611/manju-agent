# -*- coding: utf-8 -*-
"""端到端验收：剧本扩写在前端误传 local 配置时，后端仍走在线模型（doubao）。

复现根因：前端 localStorage 过期，buildModelConfig 传
    {provider:'local', model:'qwen2.5:7b'}
覆盖后端 settings 已配置的在线模型（doubao-seed-2-1-turbo-260628）。
修复后 _resolve_llm_model_config 应将「local 误传」纠正为后端 online。

机器判定：断言响应 meta.provider=='online' 且 meta.model 为 doubao 在线模型，非零退出码。
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:7788/api/v1"
EXPECT_MODEL = "doubao-seed-2-1-turbo-260628"


def _find_project():
    import sqlite3
    c = sqlite3.connect(r"D:\AI\manju_agent\data\manju_app.db")
    try:
        row = c.execute(
            "select project_id from projects "
            "where deleted_at is null order by created_at desc limit 1"
        ).fetchone()
    finally:
        c.close()
    return row[0] if row else None


def _expand(pid):
    url = "%s/projects/%s/story/expand" % (BASE, pid)
    payload = {
        "story": "张三和李四在咖啡馆相遇，两人就一件旧事展开对话。",
        # 复现前端误传：local + qwen2.5:7b（旧缓存）
        "model_config": {"provider": "local", "model": "qwen2.5:7b"},
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=400) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main():
    pid = _find_project()
    if not pid:
        print("FAIL: 未找到可用的 project_id")
        return 2
    print("project_id =", pid)

    status, resp = _expand(pid)
    print("http_status =", status)
    body = resp.get("data") if isinstance(resp, dict) else None
    meta = (body or {}).get("meta") or {}
    ds = (body or {}).get("detailed_story") or {}
    print("meta.provider   =", meta.get("provider"))
    print("meta.model      =", meta.get("model"))
    print("meta.fallback   =", meta.get("fallback"))
    print("meta.error      =", meta.get("error"))
    print("characters      =", len(ds.get("characters") or []))
    print("scenes          =", len(ds.get("scenes") or []))

    assert status == 200, "HTTP 应 200，实际 %s" % status
    assert meta.get("provider") == "online", \
        "provider 应为 online（前端 local 被纠正），实际 %r" % meta.get("provider")
    assert meta.get("model") == EXPECT_MODEL, \
        "model 应为 %s，实际 %r" % (EXPECT_MODEL, meta.get("model"))
    assert not meta.get("fallback"), \
        "在线模型应真正生效（不应走模板兜底），实际 fallback=%r error=%r" % (
            meta.get("fallback"), meta.get("error"))
    print("PASS: 前端误传 local 时，后端已纠正为在线模型 %s 且真实生效（未兜底）" % meta.get("model"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
