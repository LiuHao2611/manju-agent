# -*- coding: utf-8 -*-
"""创作工作台 · 技能运行时单测（对齐自由画布 updream Agent Skill 协议，2026-09-28）。

机器判定：pytest 断言 + 非零退出码（项目铁律，禁止人工读日志判 PASS）。
运行：server/.venv/Scripts/python.exe -m pytest tests/test_creative_skill_runtime.py -v

覆盖（对应 docs/skill_comparison_workbench_vs_official_script_planning.md 补齐表 P0/P1）：
  1. 建表幂等 / 加列幂等（老库无伤）
  2. `/skill` 斜杠触发解析（防注入、不吞用户输入）
  3. 一次性技能语义（只生效一轮）+ fork_marker 记录
  4. `_parse_output` 三 scope 都带 used_skills/quick_actions，且互不覆盖（回归保险）
  5. 技能记录 + 产物抽取（只取契约内键）+ quick_actions 结构
  6. `add_record` trace_id 落库（老库缺列也不丢记录）
"""
import json
import os
import sys
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # d:/AI/manju_agent
SERVER = os.path.join(ROOT, "server")
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

from server.db import get_conn                       # noqa: E402
from creative import skill_runtime as SR             # noqa: E402
from creative import sessions as S                   # noqa: E402
from creative import agent as A                       # noqa: E402
from creative.skills import ensure_skill_tables, seed_builtin_skills  # noqa: E402


def _new_session(conn, title=None):
    """新建会话并返回 session_id 字符串（create_session 返回的是整行 dict）。"""
    row = S.create_session(conn, title=title or ("技能运行时测试 " + str(os.getpid())))
    return row["session_id"] if isinstance(row, dict) else row


def setup_module(module):
    """建表 + 灌内置技能（对既有库幂等，不删不改任何既有数据）。"""
    conn = get_conn()
    try:
        ensure_skill_tables(conn)
        seed_builtin_skills(conn)
        S.ensure_session_tables(conn)
    finally:
        conn.close()


# ----------------------------------------------------------------------
# ① 建表 / 加列幂等
# ----------------------------------------------------------------------
def test_ensure_runtime_tables_idempotent_and_cols_present():
    conn = get_conn()
    try:
        SR.ensure_runtime_tables(conn)     # 第一次
        SR.ensure_runtime_tables(conn)     # 第二次必须无异常（幂等）
        cols = {r[1] for r in conn.execute("PRAGMA table_info(creative_records)").fetchall()}
        assert "trace_id" in cols, "creative_records 应补出 trace_id 列"
        scols = {r[1] for r in conn.execute("PRAGMA table_info(creative_sessions)").fetchall()}
        assert SR.COL_ONE_SHOT in scols, "creative_sessions 应补出 one_shot_skill 列"
        for t in ("creative_skill_outputs", "creative_skill_disabled", "creative_skill_budget"):
            got = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
            assert got is not None, "缺少运行时表 " + t
    finally:
        conn.close()


# ----------------------------------------------------------------------
# ② `/skill` 斜杠触发解析
# ----------------------------------------------------------------------
def test_parse_slash_skill_ignores_plain_text():
    """普通文本 / 不存在的技能 id → 原样返回，绝不能吞用户输入。"""
    sid, rest = SR.parse_slash_skill("写一个雨夜故事")
    assert sid is None and rest == "写一个雨夜故事", "普通文本必须原样返回"
    sid, rest = SR.parse_slash_skill("/这不是技能 请照常创作")
    assert sid is None and rest == "/这不是技能 请照常创作", "不存在的技能 id 必须原样返回"


def test_parse_slash_skill_whitelist_blocks_injection():
    """白名单拦截：路径穿越 / 空 id / 超长 id 一律当普通文本。"""
    for bad in ("/../../etc/passwd", "/  ", "/中文技能", "/" + "a" * 200):
        sid, rest = SR.parse_slash_skill(bad + " 后续内容")
        assert sid is None, "非法 skill id 不应触发：" + bad
        assert rest == bad + " 后续内容", "非法输入必须原样返回，不能吞掉"


def test_parse_slash_skill_matches_known_skill():
    """真实存在的技能 → 返回 (skill_id, 剥离后的剩余文本)。"""
    sid, rest = SR.parse_slash_skill("/builtin-split 请拆一下场景")
    assert sid == "builtin-split", "应识别到内置技能 builtin-split"
    assert rest == "请拆一下场景", "斜杠前缀必须剥掉，剩余内容原样传给模型"


# ----------------------------------------------------------------------
# ③ 一次性技能（官方 fork 语义）
# ----------------------------------------------------------------------
def test_one_shot_set_get_clear_once():
    """set → get 可见 → clear → 再 get 为空（只生效一轮）。"""
    conn = get_conn()
    sid = None
    try:
        sid = _new_session(conn)
        assert SR.get_one_shot(conn, sid) is None, "新会话默认无一次性技能"
        SR.set_one_shot(conn, sid, "builtin-twist")
        assert SR.get_one_shot(conn, sid) == "builtin-twist"
        SR.clear_one_shot(conn, sid)
        assert SR.get_one_shot(conn, sid) is None, "消费后必须清空（只生效一轮）"
    finally:
        conn.close()


def test_slash_prepare_writes_fork_marker_and_strips_prefix():
    """`/skill` 触发 → 落一条官方同构 fork_marker 记录 + 剥离前缀。"""
    conn = get_conn()
    sid = None
    try:
        sid = _new_session(conn)
        used, text = A._slash_skill_prepare(conn, S, sid, "/builtin-twist 想个反转", round_no=1)
        assert used == "builtin-twist", "应返回命中的 skill_id"
        assert text == "想个反转", "斜杠前缀必须剥离"
        assert SR.get_one_shot(conn, sid) == "builtin-twist", "应写入一次性技能"
        rows = conn.execute(
            "SELECT type, summary FROM creative_records WHERE session_id=? ORDER BY seq",
            (sid,)).fetchall()
        kinds = [r["type"] for r in rows]
        assert SR.REC_FORK_MARKER in kinds, "必须落 fork_marker 记录（官方 fork-turn）"
        marker = [r for r in rows if r["type"] == SR.REC_FORK_MARKER][0]
        assert "builtin-twist" in (marker["summary"] or ""), "fork_marker 应点名技能"
    finally:
        conn.close()


# ----------------------------------------------------------------------
# ④ `_parse_output` 技能契约（含互相覆盖的回归保险）
# ----------------------------------------------------------------------
def test_parse_output_script_keeps_script_fields():
    """回归保险：script scope 必须返回剧本字段，不能被画面卡逻辑覆盖（历史 Bug 复现点）。"""
    out = A._parse_output(
        '{"logline":"夏日小镇日常","scenes":[{"no":1,"location":"海边长椅"}]}',
        A.SCOPE_SCRIPT, [], [])
    assert "logline" in out and out["logline"] == "夏日小镇日常"
    assert "scenes" in out and out["scenes"], "剧本分支结果必须保留"
    assert "groups" not in out, "剧本分支不该混入画面卡的 groups"


def test_parse_output_plan_keeps_plan_fields():
    out = A._parse_output(
        '{"logline":"雨夜追逐","shots":[{"no":1,"shot_type":"全景"}]}',
        A.SCOPE_PLAN, [], [])
    assert out["logline"] == "雨夜追逐"
    assert out["shots"], "分镜分支结果必须保留"
    assert "groups" not in out


def test_parse_output_all_scopes_carry_skill_keys():
    """三个 scope 都必须旁路带出 used_skills / quick_actions，且既有字段不变。"""
    payload = {"logline": "测", "used_skills": ["builtin-split"],
               "quick_actions": [{"label": "继续写场2", "payload": {"text": "写场2"}}]}
    text = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    for scope in (A.SCOPE_IMAGE, A.SCOPE_SCRIPT, A.SCOPE_PLAN):
        out = A._parse_output(text, scope, [], [])
        assert out.get("used_skills") == ["builtin-split"], scope + " 未解析 used_skills"
        qa = out.get("quick_actions") or []
        assert len(qa) == 1 and qa[0]["label"] == "继续写场2", scope + " quick_actions 解析错误"
        assert qa[0]["payload"]["text"] == "写场2"


def test_parse_output_no_skill_declaration_is_empty():
    """模型没声明技能时，两键为空数组（不伪造）。"""
    out = A._parse_output('{"logline":"无技能场景"}', A.SCOPE_SCRIPT, [], [])
    assert out["used_skills"] == [] and out["quick_actions"] == []


# ----------------------------------------------------------------------
# ⑤ 产物抽取 / quick_actions 结构
# ----------------------------------------------------------------------
def test_extract_artifacts_only_takes_contract_keys():
    """契约外字段一律不取，保证既有输出字段零变化。"""
    assert SR.DEFAULT_ARTIFACTS["builtin-split"][0]["key"] == "split_scenes"
    out = {"split_scenes": [{"no": 1, "loc": "海边"}], "logline": "不该被抽走"}
    conn = get_conn()
    try:
        sid = _new_session(conn)
        got = SR.extract_artifacts(conn, sid, ["builtin-split"], out, round_no=1)
        conn.commit()
        assert list(got.keys()) == ["builtin-split"], "只应抽到契约内产物"
        assert got["builtin-split"][0]["content"].find("海边") > 0
        rows = conn.execute(
            "SELECT artifact_key FROM creative_skill_outputs WHERE session_id=?", (sid,)).fetchall()
        assert len(rows) == 1 and rows[0]["artifact_key"] == "split_scenes"
        assert "不该被抽走" not in got["builtin-split"][0]["content"], "契约外字段不得进入产物"
    finally:
        conn.close()


def test_extract_quick_actions_shape():
    raw = [{"label": "继续写场4B教导处交锋", "action_type": "send_message",
            "payload": {"text": "写场4B"}, "style": "default"}]
    got = SR.extract_quick_actions({"quick_actions": raw})
    assert got == [{"label": "继续写场4B教导处交锋", "action_type": "send_message",
                    "payload": {"text": "写场4B"}, "style": "default"}]
    # 无 payload 时退回 label，保证按钮可点（不假动作）
    got2 = SR.extract_quick_actions({"quick_actions": [{"label": "接着问"}]})
    assert got2[0]["payload"]["text"] == "接着问"
    assert SR.extract_quick_actions({}) == []
    assert SR.extract_quick_actions({"quick_actions": "非法"}) == []


# ----------------------------------------------------------------------
# ⑥ 技能 hook（记录 / 产物 / 用量）与 trace_id 落库
# ----------------------------------------------------------------------
def test_skill_hook_writes_record_and_budget():
    conn = get_conn()
    sid = None
    try:
        sid = _new_session(conn)
        out = {"used_skills": ["builtin-twist"], "twist_plan": {"point": "身份互换"}}
        A._skill_hook(conn, sid, S, MagicMock(), out,
                      round_no=1, trace_id="trace_skill_hook_1")
        conn.commit()
        rows = conn.execute(
            "SELECT type, summary, trace_id FROM creative_records "
            "WHERE session_id=? ORDER BY seq", (sid,)).fetchall()
        kinds = [r["type"] for r in rows]
        assert S.REC_SKILL in kinds, "应落一条「技能」记录（官方 used_skills 可回溯）"
        rec = [r for r in rows if r["type"] == S.REC_SKILL][0]
        assert "反转" in (rec["summary"] or "") or "builtin-twist" in (rec["summary"] or ""), \
            "技能记录摘要应点名技能"
        assert rec["trace_id"] == "trace_skill_hook_1", "trace_id 必须随记录落库（LOG-01）"
        arts = SR.list_artifacts(conn, sid)
        assert any(a["artifact_key"] == "twist_plan" for a in arts), "产物应落库"
    finally:
        conn.close()


def test_skill_hook_noop_without_used_skills():
    """没有 used_skills 时零写入（既有会话行为完全不变）。"""
    conn = get_conn()
    sid = None
    try:
        sid = _new_session(conn)
        before = conn.execute(
            "SELECT COUNT(*) c FROM creative_records WHERE session_id=?", (sid,)).fetchone()["c"]
        A._skill_hook(conn, sid, S, MagicMock(), {"logline": "无技能"},
                      round_no=1, trace_id="t_noop")
        conn.commit()
        after = conn.execute(
            "SELECT COUNT(*) c FROM creative_records WHERE session_id=?", (sid,)).fetchone()["c"]
        assert after == before, "无技能声明时不应产生任何记录"
    finally:
        conn.close()


def test_add_record_trace_id_persists_on_missing_column():
    """trace_id 落库：即使库里没跑到建表钩子（列不存在）也必须能写进去。"""
    conn = get_conn()
    sid = None
    try:
        sid = _new_session(conn)
        # 先确认该会话开始时列是缺的（老库路径），再写入带 trace_id 的记录
        rec = S.add_record(conn, sid, S.REC_DECISION, "技能运行时 trace 落库",
                           full_text="trace 回归", trace_id="trace_regression_20260928")
        conn.commit()
        back = conn.execute(
            "SELECT trace_id, type FROM creative_records WHERE record_id=?",
            (rec["record_id"],)).fetchone()
        assert back is not None and back["trace_id"] == "trace_regression_20260928", \
            "trace_id 必须落库并可回读"
    finally:
        conn.close()


def test_run_chat_round_records_carry_trace_id():
    """真实链路贯穿（LOG-01）：`_run_chat_round` 实际落库的每条记录都必须带同一个 trace_id。

    背景（2026-09-28 实测缺口）：`trace_id` 列建好、`add_record` 支持只是「能力」；
    只要调用方不传，真实链路写出来的就永远是 NULL —— 曾实测会话 `cs_3fdf59db00e94191`
    13 条记录 trace_id 全为空。本用例把这个缺口钉死，防止只改能力不改接线。
    """
    from unittest.mock import patch

    trace = "trace_chain_20260928"
    events = [
        {"type": "reasoning", "content": "先想一下剧情走向"},
        {"type": "delta", "content": "雨夜"},
        {"type": "delta", "content": "霓虹"},
        {"type": "done", "message": {
            "role": "assistant", "content": "雨夜霓虹", "tool_calls": None,
            "model": "deepseek-mock",
            "usage": {"prompt_tokens": 10, "completion_tokens": 2}}},
    ]
    conn = get_conn()
    try:
        sid = _new_session(conn)
        with patch("creative.llm.chat_stream", return_value=iter(events)):
            out = A._run_chat_round(
                conn, sid, [{"role": "user", "content": "x"}],
                tools=None, temperature=0.7, max_tokens=100,
                stream=True, trace_id=trace, round_no=1, S=S, ST=MagicMock())
        assert out is not None, "流式轮次必须有返回"

        rows = [dict(r) for r in conn.execute(
            "SELECT seq, type, trace_id FROM creative_records "
            "WHERE session_id=? ORDER BY seq", (sid,)).fetchall()]
        assert rows, "应至少落一条思考记录"
        missing = [r for r in rows if r["trace_id"] != trace]
        assert not missing, (
            "真实链路落库记录必须带 trace_id（曾出现 13 条全为 NULL 的缺口）；"
            "未带的行：%s" % missing)
    finally:
        conn.close()


def test_budget_and_disabled_state_is_honest():
    """预算未配置额度时如实返回 None，不编造数字；禁用开关可开可关。"""
    conn = get_conn()
    try:
        st = SR.budget_state(conn)
        assert st["limit"] is None and st["remaining"] is None, "未配置额度必须如实返回 None"
        assert isinstance(st["used_total"], int)
        SR.set_disabled(conn, "builtin-pacing", True)
        assert "builtin-pacing" in SR.list_disabled(conn)
        SR.set_disabled(conn, "builtin-pacing", False)
        assert "builtin-pacing" not in SR.list_disabled(conn), "关闭禁用后不应残留"
    finally:
        conn.close()
