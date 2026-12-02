# -*- coding: utf-8 -*-
"""创意工坊·灵感创作模块（M1-M4）纯逻辑层。

本包**只放业务逻辑，不放 FastAPI 端点** —— 端点统一挂在
`server/routers.py`（定点覆盖区）或 `server/_creative_extras.py` 的
`register(api)` 内，遵守 AGENTS.md「routers.py 外观红线」。

模块分工（对应开发手册 §2 目录结构）：
    dictionary.py   M1   词库：落库 / 本地索引检索 / 审核入正式库
    agent.py        M2   创作 Agent 引擎（在线模型 + Function Calling）
    tools.py        M2   search_dictionary 工具实现
    stream.py       M2   思考流 / 节点状态实时推送
    sessions.py     M3   会话管理 / 持久化
    collector.py    M4   灵感收藏 / 落入项目
    recipe.py       M4   我的配方
"""
