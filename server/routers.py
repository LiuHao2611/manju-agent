# -*- coding: utf-8 -*-
"""全部 /api/v1 路由的聚合门面（2026-11-29 按功能拆分，原单文件 470KB 触及 200KB 闸门）。

拆分结构（路由仍注册在**同一个** `api` 对象上，路径与注册顺序逐条保持不变）：

    routers_core.py      门面：加载 routers_compiled（明文源码优先 / .pyc 兜底）、
                         `api` 对象、依赖 import、跨模块共享的 helper 与常量
    routers_qq.py        QQ 机器人（服务编排 / 日志 / 配置 / 队列 / Warframe）
    routers_t2i.py       文生图 / 图生图 / 模型 / 模板 / LoRA / LLM
    routers_projects.py  项目 / 资产 / 创作
    routers_misc.py      资源库 / 首页 / 任务 / 系统 / 契约 / 设备

⚠️ 拆分铁律（改这里之前先读）
1. `api` 只在 routers_core.py 里存在一次；各功能模块 `from routers_core import api`
   后直接用 `@api.get(...)` 注册，**绝不**新建 APIRouter 再 include——老端点是用
   「先 del api.routes 里的旧实现、再用相同装饰器重新注册」的方式覆盖的，
   换成 include_router 会让旧实现复活、出现同路径双注册。
2. 「del 旧路由的 for 循环」必须和它下面那条重新注册的路由待在**同一个模块**里，
   且保持相邻顺序；拆开就会变成先注册后删除，等于把覆盖改回旧实现。
3. 新增端点按路径首段放进对应模块；拿不准的放 misc，别放 core（core 只放共享物）。
4. 每个模块显式 `from routers_core import (...)` 列出要用的名字——core 里大量
   helper 以 `_` 开头，`from routers_core import *` 带不出来。
5. 拆分前的单文件快照见 `tmp/routers.py.bak-20261129-split`（仅本地，不入 git）。
"""
from routers_core import api  # noqa: F401  对外契约：main.py 用 routers.api

# 导入即注册（模块顶层执行 `@api.xxx` 装饰器）；顺序 = 注册顺序，别随意调换。
import routers_qq        # noqa: E402,F401
import routers_t2i       # noqa: E402,F401
import routers_projects  # noqa: E402,F401
import routers_misc      # noqa: E402,F401
import routers_script    # noqa: E402,F401  # SPEC-DEV-001 剧本 v2 三级结构（2026-12-03）
import routers_storyboard  # noqa: E402,F401  # SPEC-DEV-003 分镜 v2（2026-12-03）
import routers_timeline    # noqa: E402,F401  # SPEC-DEV-006 后期时间线 v2（2026-12-03）
import routers_assets      # noqa: E402,F401  # SPEC-DEV-002 资产 v2（2026-12-03）
import routers_scene_layout  # noqa: E402,F401  # SPEC-DEV-002 C1/C3 场景空间（2026-12-04）
import routers_generation   # noqa: E402,F401  # SPEC-DEV-004 生成中心 v2（2026-12-05）
import routers_audio        # noqa: E402,F401  # SPEC-DEV-005 音频 v2（2026-12-05）
import routers_export       # noqa: E402,F401  # SPEC-DEV-006 导出 v2（2026-12-05）

__all__ = ["api"]
