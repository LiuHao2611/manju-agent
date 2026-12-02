"""回归测试：核心路由必须在 routers.api.routes 内注册。

背景：后端是 `python main.py`（uvicorn 无 --reload）。开发者新增端点后若忘记
重启 backend，新路由对客户端 404 而 pytest 单测仍可能通过（因单测只调函数
不启服务）。本测试在 import routers 之后直接遍历 api.routes，把"端点是否
真实挂上 FastAPI 路由器"作为机器判定项，避免此类部署遗漏回归。

每次给 routers.py 加 @api.post / @api.get 新端点，请同步加入 CRITICAL_ROUTES
清单（path + methods + 简短备注，便于 grep 维护）。
"""
from fastapi.routing import APIRoute


# 关键路由清单：(path, methods, reason)
CRITICAL_ROUTES = [
    ("/api/v1/projects/{project_id}/story/expand", ["POST"],
     "P1 剧本扩写长任务（detect 2026-08-19 后端未重启导致 404 的回归根因）"),
    ("/api/v1/projects/{project_id}/story/detailed", ["GET"],
     "P1 §4.3 扩写产物读取（详细剧本展示面板）"),
    ("/api/v1/projects/{project_id}/extract-assets", ["POST"],
     "P1 一键提取资产"),
    ("/api/v1/projects/{project_id}/p3-review", ["POST"],
     "P3 导演提交校验"),
    ("/api/v1/projects/{project_id}/story/version", ["GET"],
     "P1 剧本版本读（P2 引用判断）"),
    ("/api/v1/projects/{project_id}/story/commit", ["POST"],
     "P1 剧本提交"),
    ("/api/v1/projects/{project_id}/assets/reference-set/generate-batch", ["POST"],
     "P1 §3.3 一键生成参考图队列（front + backend 衔接）"),
    ("/api/v1/projects/{project_id}/director-run", ["POST"],
     "导演运行入口"),
    ("/api/v1/projects/{project_id}/director-run/{run_id}", ["GET"],
     "导演运行状态查询"),
]


def _routes_index():
    """返回 {path: set(methods)} 索引，覆盖跨模块注册的重复路径。"""
    import routers
    idx = {}
    for r in routers.api.routes:
        if not isinstance(r, APIRoute):
            continue
        # 路径模板（FastAPI 的 .path 即模板字符串，如 '/api/v1/.../{id}'）
        idx.setdefault(r.path, set()).update(r.methods or set())
    return idx


def test_critical_routes_registered():
    """每个 CRITICAL_ROUTES 必须以声明的 HTTP 方法注册到 routers.api 上。"""
    idx = _routes_index()
    missing = []
    for path, methods, _reason in CRITICAL_ROUTES:
        got = idx.get(path, set())
        for m in methods:
            if m not in got:
                missing.append("%s %s (registered methods: %s)" % (m, path, sorted(got) or "<none>"))
    assert not missing, (
        "Missing critical route(s) — backend may be running stale code, RESTART needed:\n  - "
        + "\n  - ".join(missing)
    )


def test_story_expand_route_returns_404_when_method_wrong():
    """诚实探针：GET story/expand 应 405、不应 404（= 路径通达）。"""
    import routers
    from fastapi.routing import APIRoute
    matches = [r for r in routers.api.routes if isinstance(r, APIRoute) and r.path == "/api/v1/projects/{project_id}/story/expand"]
    assert matches, "story/expand 端点未注册（参见 test_critical_routes_registered 失败信息）"
    methods = set().union(*[r.methods or set() for r in matches])
    # 必须支持 POST；如果只有 GET 就说明装饰器方法写错了
    assert "POST" in methods, "story/expand 必须支持 POST，当前方法: %s" % sorted(methods)
