# -*- coding: utf-8 -*-
"""M3 验收用 mock MCP server（stdio，不进生产链路）。

用途：让 pytest / Playwright 走**与真实外部 server 完全相同**的发现链路
（fastmcp Client → stdio 子进程 → tools/list），避免用假数据造假验收。

暴露 2 个工具：echo_tool / add_tool。

手动验证：
    server/.venv/Scripts/python.exe tests/mock_mcp_server.py
（stdio 服务，直接运行会等待客户端连接）
"""
from fastmcp import FastMCP

mcp = FastMCP("ManjuMockMCP")


@mcp.tool()
def echo_tool(text: str) -> str:
    """回显输入文本（M3 验收用）。"""
    return text


@mcp.tool()
def add_tool(a: int, b: int) -> int:
    """两数相加并返回结果（M3 验收用）。"""
    return a + b


if __name__ == "__main__":
    mcp.run()
