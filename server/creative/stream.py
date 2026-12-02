# -*- coding: utf-8 -*-
"""创意工坊·实时推送（M2-2）：WS 频道 `creative:{session_id}`。

依据《灵感创作模块·开发手册》§4 功能 M2-2。

事件类型（与前端 Workbench.vue 约定，改名需同步改前端）：
    node_update    {node_id, node_type, status, seq, title}
    record_append  {record_id, type, summary, full_text, node_id, time}
    record_update  {record_id, full_text?, reasoning?, summary?, model?,
                    duration_ms?, in_tokens?, out_tokens?, cache_hit_tokens?}
    tool_result    {record_id, query, result(命中|缺失), hits[]}
    output_ready   {output_id, variant, image_url, params}
    session_done   {session_id, status}

【必须】
  · 每个事件带 trace_id（关联同一次生成的全部事件，便于对账与排障）；
  · 事件按 node_id / record_id 可幂等对账（前端重连后拉全量再增量叠加）；
  · WS 不可用时 publish 自动 no-op（realtime.publish 内部已 try），不阻断创作。
"""
import time
import uuid
import logging

import realtime

logger = logging.getLogger("creative.stream")

CHANNEL_PREFIX = "creative"

#: 事件名常量（前端引用同一套字面量）
EVENT_NODE_UPDATE = "node_update"
EVENT_RECORD_APPEND = "record_append"
EVENT_RECORD_UPDATE = "record_update"
EVENT_TOOL_RESULT = "tool_result"
EVENT_OUTPUT_READY = "output_ready"
EVENT_SESSION_DONE = "session_done"


def _channel(session_id):
    return "%s:%s" % (CHANNEL_PREFIX, session_id)


def new_trace_id():
    return "ctr_%s" % uuid.uuid4().hex[:16]


def _emit(session_id, event, data, trace_id=None):
    payload = dict(data or {})
    payload.setdefault("trace_id", trace_id or new_trace_id())
    payload.setdefault("ts", int(time.time()))
    # 用 realtime.publish（延迟绑定，而非 from … import）以便测试可拦截、
    # 也避免 realtime 内部替换为其它实现时本模块仍持有旧引用。
    realtime.publish(_channel(session_id), event, payload)
    return payload


# ----------------------------------------------------------------------
# 五类事件
# ----------------------------------------------------------------------
def publish_node_update(session_id, node, trace_id=None):
    """画布节点状态变化（新增 / 状态流转）。"""
    return _emit(session_id, EVENT_NODE_UPDATE, {
        "node_id": node.get("node_id"),
        "node_type": node.get("node_type"),
        "title": node.get("title"),
        "status": node.get("status"),
        "seq": node.get("seq"),
        # 【多轮迭代】轮次一并下发，前端画布才能按「第 N 轮」分组实时插入
        "round_no": int(node.get("round_no") or 0),
        "content_snapshot": node.get("content_snapshot") or {},
    }, trace_id)


def publish_record_append(session_id, record, trace_id=None):
    """思考流新增一条记录（摘要 + 全文两级，决策②）。"""
    return _emit(session_id, EVENT_RECORD_APPEND, {
        "record_id": record.get("record_id"),
        "type": record.get("type"),
        "summary": record.get("summary"),
        "full_text": record.get("full_text") or "",
        "reasoning": record.get("reasoning") or "",
        "node_id": record.get("node_id"),
        "model": record.get("model") or "",
        "duration_ms": record.get("duration_ms") or 0,
        # 【指标展示】token 四字段一并推送，让前端思考流头部能实时显示
        # in→out tok、缓存命中、耗时；老前端会忽略未知字段，向后兼容。
        "in_tokens": int(record.get("in_tokens") or 0),
        "out_tokens": int(record.get("out_tokens") or 0),
        "cache_hit_tokens": int(record.get("cache_hit_tokens") or 0),
        "hit_rate": float(record.get("hit_rate") or 0),
        # 【多轮迭代】轮次（前端思考流按轮次显示徽标）
        "round_no": int(record.get("round_no") or 0),
        "time": record.get("created_at") or int(time.time()),
    }, trace_id)


def publish_record_update(session_id, record_id, trace_id=None, **fields):
    """思考流已有记录的增量更新（流式传输用）。

    支持字段（都可选，按需传）：
        full_text       增量文本（边生成边推，前端实时刷新）
        reasoning       思考/推理过程（DeepSeek-R1 等）
        summary         最终摘要（首句截取，结束流时推一次）
        model           实际调用的模型名
        duration_ms     本轮耗时
        in_tokens       prompt tokens
        out_tokens      completion tokens
        cache_hit_tokens  缓存命中 tokens
        hit_rate        命中率（0~1）
    """
    if not record_id:
        return None
    payload = {"record_id": record_id}
    for k in ("full_text", "reasoning", "summary", "model",
              "duration_ms", "in_tokens", "out_tokens",
              "cache_hit_tokens", "hit_rate"):
        if k in fields and fields[k] is not None:
            payload[k] = fields[k]
    return _emit(session_id, EVENT_RECORD_UPDATE, payload, trace_id)


def publish_tool_result(session_id, record_id, query, hit, hits=None,
                        missing=None, trace_id=None):
    """工具（search_dictionary）调用结果：命中或缺失。

    【必须】未命中也要推，让前端能立即显示"缺词建议"（手册 M2-1）。
    """
    return _emit(session_id, EVENT_TOOL_RESULT, {
        "record_id": record_id,
        "query": query,
        "result": "命中" if hit else "缺失",
        "hits": hits or [],
        "missing": missing,
    }, trace_id)


def publish_output_ready(session_id, output, trace_id=None):
    """成品就绪（主图 / 变体）。"""
    return _emit(session_id, EVENT_OUTPUT_READY, {
        "output_id": output.get("output_id"),
        "variant": output.get("variant"),
        "image_url": output.get("image_url"),
        "params": output.get("params") or {},
        "seq": output.get("seq"),
    }, trace_id)


def publish_session_done(session_id, status, trace_id=None, reason=None):
    """会话终态（CLOSE-01：已完成 / 中断 / 失败）。

    reason：中断/失败原因（如在线模型 429 限流），前端据此弹窗告知用户，
    避免"点了没反应"。老前端忽略该字段，向后兼容。
    """
    return _emit(session_id, EVENT_SESSION_DONE, {
        "session_id": session_id,
        "status": status,
        "reason": reason or "",
    }, trace_id)
