# -*- coding: utf-8 -*-
"""创意工坊·Agent 工具（M2-1）：search_dictionary。

依据《灵感创作模块·开发手册》§4 附 B（Function Calling 契约）。

【必须】
  · 工具返回**精炼词条**（tag_id/zh/en/category，≤5 条），不返回 note 等元数据
    —— 手册铁律：禁止让词库膨胀模型上下文；
  · 查不到 → 返回 hit=False，由 Agent 写入 missing_tags，
    **禁止模型编造词条**（手册禁止事项）。
"""
import logging

from creative.dictionary import search_dictionary

logger = logging.getLogger("creative.tools")

#: Function Calling 契约（开发手册 附 B）
TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": "search_dictionary",
        "description": (
            "在创意词库检索标准提示词词条。"
            "用于把用户的中文描述替换为词库里已有的标准英文提示词词条。"
            "若查不到结果，不要编造词条，应该在最终输出的 missing_tags 里记录该需求。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "要检索的中文或英文关键词，如『雨夜』『旗袍』『逆光』",
                },
                "category": {
                    "type": "string",
                    "description": "可选，限定分类（如 天气 / 服装 / 构图）",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}

TOOL_NAME = "search_dictionary"

#: Agent 侧 top_k 固定 5（手册 M2-1：top_k 用 5，控上下文）
AGENT_TOP_K = 5


def search_dictionary_tool(query, category=None, top_k=AGENT_TOP_K, conn=None):
    """执行检索工具。

    返回:
        {
          "query": str,
          "hit": bool,
          "hits": [{"tag_id","zh","en","category","hit_score"}],
          "missing": {"zh","en","category","reason"} | None   # hit=False 时给出
        }
    """
    q = (query or "").strip()
    if not q:
        return {"query": q, "hit": False, "hits": [],
                "missing": {"zh": q, "en": "", "category": "",
                            "reason": "空查询"}}

    try:
        items = search_dictionary(q, category=category or None,
                                  top_k=top_k, conn=conn)
    except Exception:
        # CLOSE-02：工具失败必须记日志并如实上报失败，不让 Agent 误以为"查无此词"
        logger.exception("[tools] search_dictionary failed q=%s", q)
        return {"query": q, "hit": False, "hits": [], "error": "检索失败",
                "missing": {"zh": q, "en": "", "category": "",
                            "reason": "词库检索失败（非未收录）"}}

    if items:
        return {"query": q, "hit": True, "hits": items, "missing": None}

    # 未命中：交给 Agent 记 missing_tags（禁止编造）
    return {
        "query": q, "hit": False, "hits": [],
        "missing": {"zh": q, "en": "", "category": category or "",
                    "reason": "词库未收录该词条"},
    }


def dispatch(name, arguments, conn=None):
    """按工具名分派（预留多工具扩展位）。未知工具名返回 error，不抛异常。"""
    if name == TOOL_NAME:
        return search_dictionary_tool(
            (arguments or {}).get("query", ""),
            (arguments or {}).get("category"),
            conn=conn,
        )
    return {"error": "未知工具: %s" % name}
