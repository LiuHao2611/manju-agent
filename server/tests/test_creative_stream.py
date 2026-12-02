# -*- coding: utf-8 -*-
"""创意工坊·流式传输（2026-09-10 F4 落地）单元测试。

覆盖：
  1. chat_stream（SSE）解析：delta 累积 / tool_calls 按 index 累积 / reasoning 增量 /
     usage 事件 / done 事件含完整 message。
  2. agent._run_chat_round 流式路径：每 chunk 推一次 ST.publish_record_update
     （full_text 累积），结束时再推一次最终 record_update（含 tokens/duration）。
  3. stream.py publish_record_update 事件 payload 字段完整性。
  4. record_update 事件名常量与文档一致。

机器判定：pytest，断言 + 非零退出。
"""
import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from unittest.mock import patch, MagicMock


def _sse_lines(chunks):
    """把 OpenAI 流式 chunk 列表转成 SSE 行（每行 'data: {json}\\n'），末尾 'data: [DONE]'。"""
    lines = []
    for c in chunks:
        lines.append("data: " + json.dumps(c, ensure_ascii=False))
    lines.append("data: [DONE]")
    return lines


class _MockResp:
    def __init__(self, status_code, lines, text=""):
        self.status_code = status_code
        self._lines = lines
        self.text = text

    def iter_lines(self, decode_unicode=True):
        for ln in self._lines:
            yield ln


# ----------------------------------------------------------------------
# 1. chat_stream 解析
# ----------------------------------------------------------------------
def test_chat_stream_parses_deltas_and_tool_calls_and_usage():
    """SSE 流：2 个文本 delta + 1 个 tool_call（按 index 累积） + 1 个 reasoning
    + 末尾 usage。验证 chat_stream 产出正确的事件序列与累积结果。"""
    from creative.llm import chat_stream
    chunks = [
        {"choices": [{"delta": {"content": "你好，"}}]},
        {"choices": [{"delta": {"content": "世界。"}}]},
        {"choices": [{"delta": {"reasoning_content": "让我想想..."}}]},
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "function": {"name": "search_dictionary",
                                                       "arguments": '{"query"'}},
        ]}}]},
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": ':"雨夜"}'}},
        ]}}]},
        {"choices": [{"finish_reason": "tool_calls"}],
         "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                   "prompt_tokens_details": {"cached_tokens": 80}}},
    ]
    lines = _sse_lines(chunks)
    mock_resp = _MockResp(200, lines)

    with patch("creative.llm.requests.post", return_value=mock_resp), \
         patch("creative.llm.ark_key", return_value="sk-test"):
        events = list(chat_stream([{"role": "user", "content": "hi"}],
                                   tools=[{"type": "function",
                                           "function": {"name": "search_dictionary"}}]))

    # 校验事件类型序列
    types = [e["type"] for e in events]
    assert "delta" in types
    assert types.count("delta") == 2
    assert "reasoning" in types
    assert "tool" in types
    assert types.count("tool") == 2   # arguments 分两段
    assert "usage" in types
    assert types[-1] == "done"
    assert "error" not in types

    # 校验 delta 累积
    deltas = [e["content"] for e in events if e["type"] == "delta"]
    assert "".join(deltas) == "你好，世界。"

    # 校验 tool 累积（args 两段拼成 {"query":"雨夜"}）
    tools = [e for e in events if e["type"] == "tool"]
    assert tools[0]["id"] == "call_1"
    assert tools[0]["name"] == "search_dictionary"
    assert tools[0]["arguments_delta"] == '{"query"'
    assert tools[1]["arguments_delta"] == ':"雨夜"}'

    # 校验 done.message 含完整 content + 完整 tool_calls
    done = events[-1]["message"]
    assert done["content"] == "你好，世界。"
    assert done["reasoning"] == "让我想想..."
    assert done["tool_calls"] and len(done["tool_calls"]) == 1
    tc0 = done["tool_calls"][0]
    assert tc0["id"] == "call_1"
    assert tc0["function"]["name"] == "search_dictionary"
    assert tc0["function"]["arguments"] == '{"query":"雨夜"}'
    assert done["usage"]["prompt_tokens"] == 100
    assert done["usage"]["completion_tokens"] == 20
    assert done["finish_reason"] == "tool_calls"


def test_chat_stream_emits_error_on_http_500():
    from creative.llm import chat_stream
    mock_resp = _MockResp(500, [], text="internal error")
    with patch("creative.llm.requests.post", return_value=mock_resp), \
         patch("creative.llm.ark_key", return_value="sk-test"):
        events = list(chat_stream([{"role": "user", "content": "x"}]))
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert "HTTP 500" in events[0]["error"]


def test_chat_stream_emits_error_when_no_key():
    from creative.llm import chat_stream
    with patch("creative.llm.ark_key", return_value=""):
        events = list(chat_stream([{"role": "user", "content": "x"}]))
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert "未配置" in events[0]["error"]


# ----------------------------------------------------------------------
# 2. agent._run_chat_round 流式路径
# ----------------------------------------------------------------------
def _fake_stream_events():
    """模拟 chat_stream 的产出：3 个 delta + 1 个 usage + 1 个 done。"""
    return iter([
        {"type": "delta", "content": "雨"},
        {"type": "delta", "content": "夜"},
        {"type": "delta", "content": "霓虹"},
        {"type": "usage", "usage": {"prompt_tokens": 50, "completion_tokens": 10,
                                     "prompt_tokens_details": {"cached_tokens": 40}}},
        {"type": "done", "message": {"role": "assistant", "content": "雨夜霓虹",
                                      "tool_calls": None,
                                      "model": "deepseek-r1",
                                      "usage": {"prompt_tokens": 50, "completion_tokens": 10}}},
    ])


def test_agent_run_chat_round_stream_pushes_record_update_per_delta():
    """流式：每个 delta 都调一次 ST.publish_record_update（full_text 累积），
    结束时再推一次最终 record_update（含 summary/tokens/duration）。"""
    from creative import agent

    conn = MagicMock()
    node = {"node_id": "nd_1", "seq": 1}
    rec = {"record_id": "cr_1", "seq": 1}
    S = MagicMock()
    ST = MagicMock()
    S.add_node.return_value = node
    S.add_record.return_value = rec
    with patch("creative.llm.chat_stream", return_value=_fake_stream_events()), \
         patch("time.time", side_effect=[100.0] + [100.5] * 12):
        result = agent._run_chat_round(conn, "sess_1",
                                        [{"role": "user", "content": "x"}],
                                        tools=None, temperature=0.7, max_tokens=100,
                                        stream=True, trace_id="t1",
                                        round_no=2, S=S, ST=ST)
    # 返回 (content, calls, dur, usage)
    assert result is not None
    content, calls, dur, _usage = result
    assert content == "雨夜霓虹"
    assert calls == []
    assert dur == 500

    # 校验 publish_record_update 被调用 3 次（每 delta）+ 1 次最终
    update_calls = ST.publish_record_update.call_args_list
    assert len(update_calls) == 4
    assert update_calls[0].kwargs["full_text"] == "雨"
    assert update_calls[1].kwargs["full_text"] == "雨夜"
    assert update_calls[2].kwargs["full_text"] == "雨夜霓虹"
    final = update_calls[3]
    # 收尾轮（无 tool_calls）full_text 按设计留空（避免把 raw 产出 JSON 当思考显示），
    # 流式进行中累积进度已通过节流写库落库（见 test_..._throttles_db_flush）。
    assert final.kwargs["full_text"] == ""
    assert "summary" in final.kwargs and final.kwargs["summary"]
    assert final.kwargs["model"] == "deepseek-r1"
    assert final.kwargs["duration_ms"] == 500
    assert final.kwargs["in_tokens"] == 50
    assert final.kwargs["out_tokens"] == 10
    assert final.kwargs["cache_hit_tokens"] == 40

    # 校验 placeholder node/record 落地，round_no 透传
    S.add_node.assert_called_once()
    assert S.add_node.call_args.kwargs.get("round_no") == 2
    S.add_record.assert_called_once()
    assert S.add_record.call_args.kwargs.get("round_no") == 2
    # 节流写库（每 8 delta 或 >1.5s）+ 收尾最终写；本例 3 delta 仅收尾 1 次
    assert S.update_record.call_count >= 1
    uk = S.update_record.call_args.kwargs
    assert uk["full_text"] == ""   # 收尾轮留空（设计）
    assert uk["in_tokens"] == 50
    assert uk["cache_hit_tokens"] == 40


def test_agent_run_chat_round_stream_error_returns_none():
    """流式：chat_stream 全程报 error → 返回 None + 节点/记录标"失败"。"""
    from creative import agent

    conn = MagicMock()
    node = {"node_id": "nd_err", "seq": 1}
    rec = {"record_id": "cr_err", "seq": 1}
    S = MagicMock()
    ST = MagicMock()
    S.add_node.return_value = node
    S.add_record.return_value = rec
    with patch("creative.llm.chat_stream",
                      return_value=iter([{"type": "error", "error": "HTTP 503"}])), \
         patch("time.time", side_effect=[200.0, 200.3]):
        result = agent._run_chat_round(conn, "sess_err",
                                        [{"role": "user", "content": "x"}],
                                        tools=None, temperature=0.7, max_tokens=100,
                                        stream=True, trace_id="t2",
                                        round_no=1, S=S, ST=ST)
    assert result is None
    S.update_node.assert_called_once()
    assert S.update_node.call_args.kwargs["status"] == "失败"
    S.update_record.assert_called_once()
    assert "流式调用失败" in S.update_record.call_args.kwargs["summary"]


# ----------------------------------------------------------------------
# 3. stream.py publish_record_update 字段完整性
# ----------------------------------------------------------------------
def test_publish_record_update_payload_has_only_present_fields():
    """patch realtime.publish 让 _emit 走完整链路（含 trace_id/ts 注入），捕获最终 payload。"""
    from creative import stream as ST
    captured = []
    def fake_pub(channel, event, data):
        captured.append((channel, event, dict(data)))
    with patch("creative.stream.realtime.publish", side_effect=fake_pub):
        ST.publish_record_update("sess_x", "cr_x", trace_id="tr",
                                  full_text="abc", summary="摘",
                                  model="m1", duration_ms=10,
                                  in_tokens=5, out_tokens=3,
                                  cache_hit_tokens=2)
    channel, event, payload = captured[0]
    assert channel == "creative:sess_x"
    assert event == "record_update"
    assert payload["record_id"] == "cr_x"
    assert payload["trace_id"] == "tr"
    assert payload["full_text"] == "abc"
    assert payload["summary"] == "摘"
    assert payload["model"] == "m1"
    assert payload["duration_ms"] == 10
    assert payload["in_tokens"] == 5
    assert payload["out_tokens"] == 3
    assert payload["cache_hit_tokens"] == 2


def test_publish_record_update_omits_unset_fields():
    from creative import stream as ST
    captured = []
    def fake_pub(channel, event, data):
        captured.append((channel, event, dict(data)))
    with patch("creative.stream.realtime.publish", side_effect=fake_pub):
        ST.publish_record_update("sess_x", "cr_x", full_text="只推文本")
    _, _, payload = captured[0]
    assert payload["full_text"] == "只推文本"
    for k in ("summary", "model", "duration_ms", "in_tokens", "out_tokens",
              "cache_hit_tokens", "reasoning", "hit_rate"):
        assert k not in payload


def test_agent_run_chat_round_stream_throttles_db_flush():
    """流式进行中节流写库：保证 WebSocket 不可用时，前端轮询（拉 DB 快照）也能看到进度，
    不会一直「生成中…」空的。

    阈值：每 8 个 delta 或 >1.5s 落一次库（last_flush 初始 0，首个 delta 即触发 1 次）。
    断言 S.update_record 被调用 ≥2 次：节流 flush + 收尾最终写。
    """
    from creative import agent

    words = ["雨", "夜", "霓", "虹", "灯", "火", "街", "头", "微", "光"]
    events = [{"type": "delta", "content": w} for w in words]
    full = "".join(words)
    events.append({"type": "done", "message": {
        "role": "assistant", "content": full, "tool_calls": None,
        "model": "deepseek-r1",
        "usage": {"prompt_tokens": 10, "completion_tokens": 5}}})

    conn = MagicMock()
    node = {"node_id": "nd_flush", "seq": 1}
    rec = {"record_id": "cr_flush", "seq": 1}
    S = MagicMock()
    ST = MagicMock()
    S.add_node.return_value = node
    S.add_record.return_value = rec

    with patch("creative.llm.chat_stream", return_value=iter(events)):
        result = agent._run_chat_round(
            conn, "sess_flush", [{"role": "user", "content": "x"}],
            tools=None, temperature=0.7, max_tokens=100,
            stream=True, trace_id="t_flush", round_no=1, S=S, ST=ST)

    assert result is not None
    assert result[0] == full
    # 节流 flush（每 8 delta 或 >1.5s）+ 收尾最终写，至少 2 次
    assert S.update_record.call_count >= 2, \
        "流式进行中应节流写库（DB 进度可见），且收尾再写一次"
    # 节流 flush 应写入累积 full_text（非空），保证轮询兜底可见；
    # 收尾轮 full_text 留空（设计，避免 raw 产出当思考显示），故查 flush 调用而非收尾。
    flushed = [c.kwargs.get("full_text", "") for c in S.update_record.call_args_list]
    assert any(flushed), "流式进行中应节流写库写入累积 full_text（轮询兜底可见）"
    assert S.update_record.call_args.kwargs["full_text"] == ""  # 收尾留空（设计）
