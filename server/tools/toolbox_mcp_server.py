# -*- coding: utf-8 -*-
"""创意工坊·内置 MCP 工具箱（M3「默认 MCP」占位实现）。

随库 seed 为 `mcp_builtin_toolbox`，并默认绑定到两个内置角色——让
「切角色 → MCP 变化 → 工具清单注入 system_prompt」开箱可见、可探活、可验证。
后续接真实外部 MCP 服务时，可注销它并注册真实 server（绑定关系用户可改）。

由后端进程（server/.venv python，含 fastmcp）以 stdio 子进程拉起。
"""
from fastmcp import FastMCP

mcp = FastMCP("ManjuToolbox")


@mcp.tool()
def word_count(text: str) -> int:
    """统计文本字数（创作时校验台词 / 描述长度）。"""
    return len((text or "").strip())


@mcp.tool()
def echo_tool(text: str) -> str:
    """回显输入文本（连通性自检）。"""
    return text


if __name__ == "__main__":
    mcp.run()
