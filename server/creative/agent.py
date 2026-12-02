# -*- coding: utf-8 -*-
"""创意工坊·创作 Agent 引擎（M2-1）。

依据《灵感创作模块·开发手册》§4 功能 M2-1 + 附 A（角色 System Prompt）+ 附 B（工具契约）。

【实现逻辑（手册 0.2 铁律：输入→处理→输出）】
输入: session_id + mode(主题|看图|自由) + input_data{text|image_url}
处理: ①在线模型（画面企划官 System Prompt）+ Function Calling 注册 search_dictionary
      ②循环（思考 → 调工具 → 观察 → 继续），单会话工具调用 ≤8 次，超限强制输出
      ③每步：写 creative_nodes（细粒度节点，决策①）+ creative_records（摘要/全文两级，
        决策②）+ WS 推 creative:{session_id}（实时进度铁律）
      ④查不到的词记 missing_tags，**禁止模型编造词条**
输出: 提示词(zh/en) + 变体 + 负面词 + used_tags + missing_tags，逐步实时推送

【降级链 REDUN-01】模型不支持 Function Calling 时，退化为"文本标记协议"：
识别模型输出里的 `SEARCH[...]`，由本引擎代执行检索并把结果回灌继续对话。

【选型说明】Agent 循环为业界标准范式（OpenAI Function Calling 多轮 tool_calls 循环 +
max_iterations 上限），参考 2026 年主流实现；本项目用 requests 直连 OpenAI 兼容端点
（既有 `_extras_chat_json` 同款通道），不引入 openai SDK 以免新增依赖。
"""
import json
import re
import time
import threading
import logging

# chat / chat_stream 不在模块级 import：保留局部导入，让测试 monkeypatch
# `creative.llm.chat` / `chat_stream` 时能通过函数级 `from ... import` 重新解析生效。
# 详见 server/tests/test_creative_stream.py 与既有 test_creative_agent.py 的 mock 模式。

logger = logging.getLogger("creative.agent")

# 2026-09-21 标准 AgentC 内核接线：创作主循环不再手写 _run_loop，改为构建标准
# AgentContext 交给 creative.agent_c.CreativeAgent（对齐 server/director 的 AgentInterface
# 契约）执行。外部入口 start_creation / refine_creation 签名与返回形状保持不变。
from director.agent_interface import AgentContext
from creative.agent_c import run_agent

#: 角色 scope（与 creative.roles 一致；用于按角色分流输出契约，修复 bug A）
try:
    from creative import roles as _ROLES
    SCOPE_IMAGE = _ROLES.SCOPE_IMAGE
    SCOPE_SCRIPT = _ROLES.SCOPE_SCRIPT
    SCOPE_PLAN = _ROLES.SCOPE_PLAN
    SCOPE_CUSTOM = _ROLES.SCOPE_CUSTOM
except Exception:  # pragma: no cover
    SCOPE_IMAGE, SCOPE_SCRIPT, SCOPE_PLAN, SCOPE_CUSTOM = "image", "script", "plan", "custom"

#: 单会话工具调用上限（手册 M2-1 硬指标）
MAX_TOOL_CALLS = 8
#: 对话轮次上限（= 工具轮 + 收尾轮，防死循环）
MAX_ROUNDS = MAX_TOOL_CALLS + 3
#: 单会话追问轮次上限（多轮迭代·方案 B；与工具上限对齐，可配置）
MAX_REFINE_ROUNDS = 8

#: 追问润色的 user 消息模板：明确"基于上一版改"，避免模型另起炉灶重跑首轮。
#: 【2026-09-17 聊天/成品解耦】不再强制 JSON —— 与角色输出契约保持一致：
#: 先像聊天一样用自然语言回答，可直接出图的英文提示词按约定放进 ``` 代码块，
#: 画面卡再从这段自由回答里确定性提取（用户诉求：自由对话 + 卡片只是整理，不逼格式）。
REFINE_USER_TPL = (
    "请在你上一版结果的基础上，按我的修改意见调整，然后**像聊天一样用自然语言**"
    "说明你改了什么、最终结果是什么（不要只丢一个 JSON）：\n%s\n"
    "要求：①保留不受影响的描述；②可直接出图的英文提示词仍按约定整段放进一个 ``` 代码块；"
    "③若新增了视觉元素，需要查词库就先调 search_dictionary。"
)

#: 文本标记协议（Function Calling 不可用时的降级通道）
_MARK_RE = re.compile(r"SEARCH\[([^\]]{1,60})\]")

#: ----------------------------------------------------------------------
#: Agent 角色定义（用户可在创作工作台「角色卡片」编辑，中文、无 JSON/英文名）
#:
#: 【为什么拆开】原 SYSTEM_PROMPT 里混着两类内容：
#:   ① 角色身份/职责/准则 —— 用户看得懂、想改的部分；
#:   ② 输出 JSON 结构约定 —— 给模型机器解析的契约，改坏就解析失败。
#: 这里把 ① 做成可编辑字段（中文），② 固定为 _OUTPUT_CONTRACT 自动附加，
#: 用户永远看不到 JSON，改角色也不会把输出契约改坏。
#: ----------------------------------------------------------------------
ROLE_SETTING_KEY = "creativeAgentRole"

DEFAULT_ROLE = {
    "name": "画面企划官",
    "duty": "把创作主题（或图片描述）转成可直接送文生图出图的画面提示词",
    "scope": SCOPE_IMAGE,
    "rules": [
        "画面描述必须覆盖六要素：主体、动作、场景、光影、质感、构图",
        "中英双语：中文描述画面，英文提示词要地道（英文才是真正送模型的）",
        "克制，不堆词：只保留对画面有实质影响的词，避免空洞堆砌",
        "优先使用词库标准词：遇到常见视觉词先检索词库取标准英文词条",
        "查不到绝不编造：词库没有就记入缺词清单，不要自己生造一个",
        "禁止输出剧情、剧本、分镜脚本 —— 只负责「一个画面」",
    ],
    "max_tools": 8,
}

#: 输出契约（固定，不暴露给用户编辑；按角色 scope 分流，修复 bug A：
#: 剧本/企划角色曾被强制套图像提示词契约，返回「画面描述」而非剧本/分镜）。
#: 每个契约都是「只输出一个 JSON 对象」的机器可解析结构。
_OUTPUT_CONTRACTS = {
    SCOPE_IMAGE: """
【作答方式：像和人聊天一样用自然语言自由回答，不要套固定格式、不要输出 JSON】
· 先用正常的人话把思路/方案讲清楚，可以一次给多组（组数不限，用户要几组就给几组），结尾可以补一段「使用建议」。
· 凡是「可直接送文生图出图的英文提示词」，必须**整段单独放进一个 ``` 代码块**（一个代码块 = 一条提示词）；
  代码块上方用一行小标题说明这组是什么，例如「① 生物·山脉级泰坦龙兽」。
· 每条英文提示词的代码块下方另起一行，用「中文对照：」开头写一句对应的中文画面描述。
· 需要负面词时，用「负向提示词：」开头，并把英文负面词也放进一个 ``` 代码块。
· 其余讲解、建议、参数说明用中文正常写即可；不要为了凑格式而堆砌，也不要只丢一串提示词一句话不讲。
""",
    SCOPE_SCRIPT: """
【作答方式：先像和人聊天一样用自然语言把故事讲清楚，不要只丢一个 JSON】
· 先用正常的人话讲：故事梗概、起承转合怎么走、每个场景怎么拍、人物动机是什么；
· 讲完之后，**在最后附一个 ```json 代码块**，把结构化数据交给下游（字段见下），
  代码块之外不要再重复 JSON，其余讲解正常用中文写即可；
· ⚠️ 这个代码块必须是**合法 JSON**：字符串内部**不要出现英文双引号**（对白请用中文引号
  「」或“”），也不要写注释、不要有多余逗号；否则整块解析失败，卡片的分场/人物会全部空掉。
· 需要查词库就先调 search_dictionary，用词要贴合剧情。

```json
{
  "logline": "一句话梗概（含核心冲突）",
  "beats": [{"name": "起", "content": "..."}, {"name": "承", "content": "..."},
            {"name": "转", "content": "..."}, {"name": "合", "content": "..."}],
  "scenes": [{"no": 1, "location": "场景", "time": "时段",
              "characters": ["角色名"],
              "action": "动作/场面描写（视觉化、可执行）",
              "dialogue": "关键对白（可选）"}],
  "characters": [{"name": "角色名", "motivation": "动机", "trait": "性格特质"}],
  "used_tags": [{"zh": "雨夜", "en": "rainy night"}],
  "missing_tags": [{"zh": "未收录词", "en": "", "category": "分类",
                    "reason": "需要", "confidence": 0.8}]
}
```
""",
    SCOPE_PLAN: """
【作答方式：先像和人聊天一样用自然语言讲清分镜思路，不要只丢一个 JSON】
· 先用正常的人话讲：整体节奏、镜头怎么切、每颗镜头的画面与运镜；
· 讲完之后，**在最后附一个 ```json 代码块**，把结构化分镜数据交给下游（字段见下），
  代码块之外不要再重复 JSON；
· ⚠️ 这个代码块必须是**合法 JSON**：字符串内部**不要出现英文双引号**（对白请用中文引号
  「」或“”），也不要写注释、不要有多余逗号。
· 需要查词库就先调 search_dictionary。

```json
{
  "logline": "一句话梗概",
  "shots": [{"no": 1, "shot_type": "全景/中景/近景/特写", "camera": "运镜方式",
             "angle": "视角", "action": "画面内容与动作", "dialogue": "对白（可选）"}],
  "used_tags": [{"zh": "雨夜", "en": "rainy night"}],
  "missing_tags": [{"zh": "未收录词", "en": "", "category": "分类",
                    "reason": "需要", "confidence": 0.8}]
}
```
""",
}


def _output_contract(scope):
    """按角色 scope 取输出契约；未识别的 scope 回退到图像契约（向后兼容）。"""
    if scope in _OUTPUT_CONTRACTS:
        return _OUTPUT_CONTRACTS[scope]
    return _OUTPUT_CONTRACTS[SCOPE_IMAGE]


def get_role():
    """读取当前 Agent 角色定义（含默认值兜底）。失败返回 DEFAULT_ROLE。"""
    try:
        from db import get_conn, get_setting
        conn = get_conn()
        try:
            role = get_setting(conn, ROLE_SETTING_KEY) or {}
        finally:
            conn.close()
        if not isinstance(role, dict) or not role.get("name"):
            return dict(DEFAULT_ROLE)
        rules = [str(r) for r in (role.get("rules") or []) if str(r).strip()]
        return {
            "name": str(role.get("name") or DEFAULT_ROLE["name"])[:40],
            "duty": str(role.get("duty") or DEFAULT_ROLE["duty"])[:300],
            "scope": str(role.get("scope") or DEFAULT_ROLE["scope"]),
            "rules": rules or list(DEFAULT_ROLE["rules"]),
            "max_tools": int(role.get("max_tools") or DEFAULT_ROLE["max_tools"]),
        }
    except Exception:
        logger.warning("[agent] get_role failed, fallback default")
        return dict(DEFAULT_ROLE)


def save_role(role):
    """保存 Agent 角色定义（settings 表）。返回规范化后的 role dict。"""
    if not isinstance(role, dict):
        raise ValueError("角色定义格式不正确")
    name = str(role.get("name") or "").strip()
    if not name:
        raise ValueError("请填写角色名称")
    rules = [str(r).strip() for r in (role.get("rules") or []) if str(r).strip()]
    try:
        max_tools = int(role.get("max_tools") or DEFAULT_ROLE["max_tools"])
    except Exception:
        max_tools = DEFAULT_ROLE["max_tools"]
    max_tools = max(1, min(20, max_tools))
    norm = {
        "name": name[:40],
        "duty": str(role.get("duty") or "").strip()[:300],
        "rules": rules[:20],
        "max_tools": max_tools,
    }
    from db import get_conn, set_setting
    conn = get_conn()
    try:
        set_setting(conn, ROLE_SETTING_KEY, norm)
    finally:
        conn.close()
    logger.info("[agent] role saved name=%s rules=%d", norm["name"], len(norm["rules"]))
    return norm


def build_system_prompt(role=None, role_id=None, activated_skill_ids=None):
    """拼装创作链路的 SYSTEM_PROMPT（自动附加输出契约）。

    角色来源优先级（2026-09 打通 M1 多角色库）：
      1. 显式传入的 role dict；
      2. role_id → creative_roles 多角色库（含工作准则 + 技能段 + MCP 工具段，
         由 roles.build_role_system_prompt 拼装）；
      3. settings 旧单角色 / DEFAULT_ROLE 兜底（历史行为不变）。
    角色库路径同样追加 _OUTPUT_CONTRACT，保证角色怎么改都不会弄坏 JSON 输出契约。
    activated_skill_ids：本会话「激活」的技能（叠加层，独立于角色静态 skills_json），
    其 system_extra 追加到提示词（Phase 4）。
    """
    if role is None and role_id:
        try:
            from db import get_conn
            from creative import roles as ROLES
            conn = get_conn()
            try:
                lib_role = ROLES.get_role(conn, role_id)
            finally:
                conn.close()
            if lib_role:
                scope = lib_role.get("scope") or SCOPE_IMAGE
                base = ROLES.build_role_system_prompt(lib_role, conn) + "\n" + _output_contract(scope)
                return _append_activated_skills(base, activated_skill_ids)
        except Exception as e:
            # CLOSE-02：落日志不静默；回退旧链路保证创作不中断
            logger.warning("[agent] build_system_prompt(role_id=%s) failed: %s", role_id, e)
    r = role or get_role()
    scope = r.get("scope") or SCOPE_IMAGE
    lines = ["你是一位懂电影语言与质感细节的「%s」。" % r["name"], ""]
    if r.get("duty"):
        lines.append("任务：%s" % r["duty"])
        lines.append("")
    if r.get("rules"):
        lines.append("工作准则：")
        for i, rule in enumerate(r["rules"], 1):
            lines.append("%d. %s" % (i, rule))
        lines.append("")
    lines.append("工具调用上限 %d 次，用完必须直接输出最终结果。" % r.get("max_tools", 8))
    if not any("优先使用词库" in x for x in r.get("rules", [])):
        lines.append("遇到常见视觉词时优先调用 search_dictionary 取标准词条。")
    if not any("绝不编造" in x for x in r.get("rules", [])):
        lines.append("词库查不到就记入 missing_tags，绝不编造。")
    lines.append(_output_contract(scope))
    return _append_activated_skills("\n".join(lines), activated_skill_ids)


def _append_activated_skills(base, ids):
    """把本会话「激活」的技能 system_extra 追加到 system prompt（Phase 4）。

    叠加层：独立于角色静态 skills_json；任一技能缺失/异常都不阻断创作（CLOSE-02）。
    """
    if not ids:
        return base
    try:
        from db import get_conn
        from creative import skills as CS
        conn = get_conn()
        try:
            block = []
            for sid in ids:
                sk = CS.get_skill(conn, sid)
                extra = (sk or {}).get("system_extra") or ""
                if extra:
                    block.append("### 已激活技能：%s\n%s" % ((sk or {}).get("name") or sid, extra))
            if block:
                return (base + "\n\n## 本会话已激活技能（追加能力）\n" + "\n\n".join(block)
                        + _USED_SKILLS_CONTRACT)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("[agent] append activated skills failed: %s", e)
    return base


#: 【技能运行时·2026-09-28】「本轮生效技能」声明契约（对齐官方 Agent Skill 协议
#: 的 used_skills）。只在「本会话已激活技能」段出现（_append_activated_skills），
#: 即没有任何激活技能时这段不注入 —— 零技能会话的 prompt 一字不改（无创）。
_USED_SKILLS_CONTRACT = """
### 本轮生效技能声明（必填）
在你本轮**最终产出**里，必须声明这一轮真正生效的技能，否则技能结果无法被下游定位：
· 若你按上面的技能产出契约产出了内容（如场景拆分表 / 反转点设计 / 节奏评估），就在 JSON 里加一行
  `"used_skills": ["builtin-split"]`（用技能 id，多个技能用英文逗号分隔）；
· 若本轮是画面角色（不产 JSON），就在回答的**最后单独一行**写 `used_skills: builtin-split`；
· ⚠️ 只写你**确实按该技能产出过内容**的技能 id，**没有生效的技能绝对不要写**，
  更不能为了凑数把全部技能列上（虚假声明会污染技能产物与用量统计）。
"""

#: 兼容旧引用：动态取当前角色对应的 system prompt
def SYSTEM_PROMPT():  # noqa: N802（保留常量风格调用点为函数）
    return build_system_prompt()


INTENT_SYSTEM = """你是创作意图理解助手。把用户的创作主题解析成结构化要素。

只输出一个 JSON 对象，不要额外文字：
{
  "subject": "主体（谁/什么）",
  "action": "动作/姿态",
  "scene": "场景/环境",
  "style": "风格/质感（如 电影感/胶片/赛博/古风）",
  "mood": "情绪氛围",
  "audience": "目标受众（可选）",
  "note": "一句话理解说明（可选）"
}
若某项无法从主题推断，留空字符串。
"""


# ----------------------------------------------------------------------
# 中止控制（顶部 [⏹停止] 按钮）
# ----------------------------------------------------------------------
_ABORT = set()
_ABORT_LOCK = threading.Lock()


def request_stop(session_id):
    """请求中断创作（由 /creative/session/stop 调用）。"""
    with _ABORT_LOCK:
        _ABORT.add(session_id)


def is_stopped(session_id):
    with _ABORT_LOCK:
        return session_id in _ABORT


def _clear_stop(session_id):
    with _ABORT_LOCK:
        _ABORT.discard(session_id)


# ----------------------------------------------------------------------
# 一轮 chat（流式/非流式统一入口）
# ----------------------------------------------------------------------
def _run_chat_round(conn, session_id, messages, tools, temperature, max_tokens,
                    stream, trace_id, round_no, S, ST, model=None):
    """执行一轮 chat，返回 (content, calls, dur)；LLM 整体失败返回 None。

    stream=False：一次 chat() 返回；helper 内部落 AI 思考节点+记录（带 token 指标）。
    stream=True：先建 placeholder 节点+记录（带 round_no），边生成边
    publish_record_update 推 full_text/reasoning 增量；流式结束统一 update_record
    + 推一次最终 record_update（含 summary/tokens/duration）。失败时把节点/记录
    标"失败"并回 None，由调用方走 _llm_failure_reason 兜底。
    """
    # 局部 import：让 monkeypatch 替换 creative.llm.chat / chat_stream 后，
    # 每次调用都从模块重新读取最新绑定（与既有 test_creative_agent.py 兼容）。
    from creative.llm import chat, chat_stream
    t0 = time.time()
    if not stream:
        msg = chat(messages, tools=tools, temperature=temperature,
                   max_tokens=max_tokens, model=model)
        dur = int((time.time() - t0) * 1000)
        if msg is None:
            return None
        content = msg.get("content") or ""
        calls = msg.get("tool_calls") or []
        usage = msg.get("usage") or {}
        model = msg.get("model") or ""
        reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
        if content.strip():
            # 【聊天/成品解耦】收尾轮（无 tool_calls）的 content：
            #  · 自由作答（非 JSON，画面卡场景）→ 视为 AI 的聊天回答，完整写入 full_text，
            #    思考流可像正常对话一样完整展示（画面卡只是从这段回答里派生的提示词视图）。
            #  · JSON 收尾轮（剧本/分镜/旧格式）→ 仍不把 raw JSON 当「思考过程」展示，
            #    仅当模型附带 reasoning 时补一条只存推理链的记录（避免乱码）。
            is_final = not calls
            looks_json = content.lstrip()[:1] in ("{", "[")
            if (not is_final) or reasoning.strip() or not looks_json:
                # 记录内容统一由 _final_record_payload 决定（自由作答→保留完整回答，
                # 推理链只进 reasoning 字段，绝不顶替回答）。
                summary, full = _final_record_payload(content, reasoning, is_final)
                node = S.add_node(conn, session_id, "AI 思考",
                                  title=(_summarize(content)[:30] or "思考"),
                                  status="完成", content={"text": content},
                                  round_no=round_no)
                ST.publish_node_update(session_id, node, trace_id)
                in_tok = int((usage or {}).get("prompt_tokens") or 0)
                out_tok = int((usage or {}).get("completion_tokens") or 0)
                cache_tok = int(((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
                hit = (cache_tok / in_tok) if in_tok else 0
                rec = S.add_record(conn, session_id, S.REC_THINK,
                                   summary=summary, full_text=full,
                                   reasoning=reasoning,
                                   node_id=node["node_id"], duration_ms=dur,
                                   round_no=round_no,
                                   model=model, in_tokens=in_tok,
                                   out_tokens=out_tok, cache_hit_tokens=cache_tok,
                                   hit_rate=hit, trace_id=trace_id)
                ST.publish_record_append(session_id, rec, trace_id)
        return content, calls, dur, _usage_kw(msg if not stream else {"usage": usage})

    # ===== 流式 =====
    node = S.add_node(conn, session_id, "AI 思考", title="思考中…",
                      status="进行中", content={"text": ""}, round_no=round_no)
    ST.publish_node_update(session_id, node, trace_id)
    rec = S.add_record(conn, session_id, S.REC_THINK, summary="生成中…",
                       full_text="", node_id=node["node_id"], round_no=round_no,
                       trace_id=trace_id)
    ST.publish_record_append(session_id, rec, trace_id)
    rec_id = rec["record_id"]

    accumulated = ""
    reasoning_acc = ""
    tcs = {}
    usage = {}
    final_msg = None
    err = None
    last_flush = 0.0
    delta_count = 0
    reasoning_count = 0

    def _flush_stream():
        # 【流式可见·兜底】后端流式进行中默认只推 WS 不写库，DB 快照 full_text 为空；
        # WS 不可用时前端轮询每 3s 拉全量会把实时累积值覆盖成空。节流写库，
        # 让轮询兜底也能看到进度（避免「生成中…」一直空、像没在生成）。
        nonlocal last_flush
        try:
            S.update_record(conn, rec_id, full_text=accumulated, reasoning=reasoning_acc)
        except Exception:
            logger.exception("[agent] stream db flush failed")
        last_flush = time.time()

    def _should_flush(step_count):
        # 每 ~1.5s 或每 8 个增量落一次库（生产低频、测试可触发）
        return step_count % 8 == 0 or time.time() - last_flush > 1.5

    try:
        for ev in chat_stream(messages, tools=tools, temperature=temperature,
                              max_tokens=max_tokens, model=model):
            if ev["type"] == "delta":
                accumulated += ev["content"]
                delta_count += 1
                ST.publish_record_update(session_id, rec_id,
                                          full_text=accumulated, trace_id=trace_id)
                if accumulated and _should_flush(delta_count):
                    _flush_stream()
            elif ev["type"] == "reasoning":
                reasoning_acc += ev["content"]
                reasoning_count += 1
                ST.publish_record_update(session_id, rec_id,
                                          reasoning=reasoning_acc, trace_id=trace_id)
                if reasoning_acc and _should_flush(reasoning_count):
                    _flush_stream()
            elif ev["type"] == "tool":
                idx = ev["index"]
                cur = tcs.get(idx)
                if cur is None:
                    cur = {"id": "", "type": "function",
                           "function": {"name": "", "arguments": ""}}
                    tcs[idx] = cur
                if ev.get("id"):
                    cur["id"] = ev["id"]
                if ev.get("name"):
                    cur["function"]["name"] = ev["name"]
                if "arguments_delta" in ev:
                    cur["function"]["arguments"] += ev["arguments_delta"]
            elif ev["type"] == "usage":
                usage = ev["usage"]
            elif ev["type"] == "done":
                final_msg = ev.get("message") or {}
            elif ev["type"] == "error":
                err = ev.get("error") or "未知错误"
                break
    except Exception as e:
        logger.exception("[agent] chat_stream exception")
        err = str(e)[:300]

    dur = int((time.time() - t0) * 1000)
    content = accumulated
    calls = [tcs[i] for i in sorted(tcs.keys())] if tcs else []
    model = (final_msg or {}).get("model") or _current_model()
    in_tok = int((usage or {}).get("prompt_tokens") or 0)
    out_tok = int((usage or {}).get("completion_tokens") or 0)
    cache_tok = int(((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

    if err and not content and not calls:
        S.update_node(conn, node["node_id"], status="失败", content={"text": ""})
        ST.publish_node_update(session_id, node, trace_id)
        try:
            S.update_record(conn, rec_id,
                            summary="流式调用失败：" + err[:200],
                            duration_ms=dur)
        except Exception:
            logger.exception("[agent] update_record failed on stream error")
        return None

    is_final = not calls
    # 【聊天/成品解耦】收尾轮的记录内容统一由 _final_record_payload 决定
    # （自由作答→保留完整回答；JSON→留空不展示 raw JSON）。
    summary, final_full = _final_record_payload(content, reasoning_acc, is_final)
    status = "完成" if (content.strip() or calls) else "失败"
    S.update_node(conn, node["node_id"], status=status, content={"text": content})
    ST.publish_node_update(session_id, node, trace_id)
    S.update_record(conn, rec_id, summary=summary, full_text=final_full,
                    reasoning=reasoning_acc,
                    model=(final_msg or {}).get("model") or "",
                    duration_ms=dur,
                    in_tokens=in_tok, out_tokens=out_tok,
                    cache_hit_tokens=cache_tok)
    ST.publish_record_update(
        session_id, rec_id,
        full_text=final_full, summary=summary, reasoning=reasoning_acc,
        model=(final_msg or {}).get("model") or "", duration_ms=dur,
        in_tokens=in_tok, out_tokens=out_tok,
        cache_hit_tokens=cache_tok, trace_id=trace_id)
    return content, calls, dur, _usage_kw(
        {"usage": usage, "model": (final_msg or {}).get("model") or ""})


# ----------------------------------------------------------------------
# 主循环
# ----------------------------------------------------------------------
def _slash_skill_prepare(conn, S, session_id, text, round_no=0):
    """【技能运行时·2026-09-28】解析 ``/skill_id 剩余内容``（对齐官方 fork-turn + fork_marker）。

    返回 ``(skill_id_or_None, stripped_text)``。非斜杠指令 / 技能 id 不存在 →
    ``(None, 原样 text)``，**绝不吞用户输入**（宁可不触发也不能改用户的消息）。
    命中则：写一次性技能列 → 记一次预算 → 落一条官方同构 fork_marker 记录。
    """
    from creative import skill_runtime as SR
    sid, rest = SR.parse_slash_skill(text)
    if not sid:
        return None, text
    try:
        SR.set_one_shot(conn, session_id, sid)
        SR.bump_budget(conn, sid)
        SR.add_fork_marker(conn, S, session_id, sid, round_no=round_no)
        logger.info("[agent] slash skill triggered session=%s skill=%s", session_id, sid)
    except Exception as e:   # CLOSE-02：不静默吞，但技能触发失败不能拦住用户发消息
        logger.warning("[agent] slash skill prepare failed session=%s: %s", session_id, e)
    return sid, (rest or text)


def _activated_skill_ids(conn, S, session_id, srow=None):
    """本会话「激活技能」= 静态 activated_skills + 一次性 one_shot（去重保序）。

    官方语义：``/skill`` 触发的技能只生效一轮；本轮注入后由调用方在流程收尾时
    调 ``clear_one_shot`` 消费掉，下一条消息不再自动加载。
    """
    ids = [s for s in (S._safe_json((srow or {}).get("activated_skills")) or [])
           if isinstance(s, str) and s.strip()]
    try:
        from creative import skill_runtime as SR
        one = SR.get_one_shot(conn, session_id)
        if one and one not in ids:
            ids.append(one)
    except Exception as e:
        logger.warning("[agent] read one_shot skill failed: %s", e)
    return ids


def start_creation(session_id, mode="主题", input_data=None, conn=None, stream=False,
                   model=None):
    """执行一次创作（同步，耗时；应在后台线程调用）。

    stream=True 时：主 chat 轮次走 chat_stream 生成器，边生成边把
    full_text/reasoning 增量推 WS（record_update 事件），前端实时渲染思考流；
    stream=False 时：保持原有非流式行为（一次返回），向后兼容。
    model：会话级模型覆盖（工作台下拉选择）；空则用设置页 ark_model()。

    返回产出 dict（含 prompt_zh/en/negative/variants/used_tags/missing_tags）。
    任何异常都要落到会话状态（中断）+ 记日志，禁止静默吞（CLOSE-02）。
    """
    from db import get_conn
    from creative import sessions as S
    from creative import stream as ST
    from creative import tools as T
    from creative.llm import chat, chat_stream

    own = conn is None
    if own:
        conn = get_conn()

    input_data = input_data or {}
    text = (input_data.get("text") or "").strip()
    trace_id = ST.new_trace_id()
    used_tags, missing_tags = [], []

    try:
        S.ensure_session_tables(conn)
        S.update_session(conn, session_id, status=S.STATUS_RUNNING)
        _clear_stop(session_id)
        round_no = _next_round(conn, session_id, S)
        # 【技能运行时】`/skill_id` 斜杠显式触发（官方 fork-turn）。此处 round_no 尚未
        # 用于记录，先用当前值写 fork_marker；失败不影响主线（_slash_skill_prepare 内部已兜）。
        text = _slash_skill_prepare(conn, S, session_id, text, round_no=round_no)[1]

        # ---- n1 主题输入 ----
        # 注意：只经 _push_record 写一次（落库 + 推 WS），
        # 不要在外面再单独 add_record 一次，否则思考流出现两条重复的「用户」记录。
        n1 = S.add_node(conn, session_id, "主题输入", title=text[:40] or "主题输入",
                        status="完成", content={"text": text, "mode": mode},
                        round_no=round_no)
        ST.publish_node_update(session_id, n1, trace_id)
        _push_record(conn, session_id, S, ST, {
            "record_id": None, "type": S.REC_USER, "summary": text[:200],
            "full_text": text, "node_id": n1["node_id"], "round_no": round_no,
        }, trace_id)

        # ---- n2 意图解析（手册 10 类节点·独立节点，决策①细粒度）----
        intent_els = {"subject": "", "action": "", "scene": "", "style": "", "mood": "", "audience": ""}
        intent_note = ""
        intent_dur = 0
        intent_model = ""
        intent_ukw = {}
        # ir 必须在 try 外先绑定：意图解析的 chat() 抛异常（在线模型抖动/URL 构建失败）时，
        # 下方 (ir or {}).get(...) 会抛 UnboundLocalError 中断整个创作，破坏此处
        # 「失败则降级为本地启发式解析」的设计意图（2026-09-15 修复）。
        ir = None
        try:
            t0 = time.time()
            ir = chat([{"role": "system", "content": INTENT_SYSTEM},
                       {"role": "user", "content": "主题类型：%s\n主题：%s" % (mode, text)}],
                      temperature=0.3, max_tokens=400, model=model)
            intent_dur = int((time.time() - t0) * 1000)
            if ir and ir.get("content"):
                ip = _extract_json(ir["content"]) or {}
                for k in intent_els:
                    intent_els[k] = (ip.get(k) or "").strip()
                intent_note = (ip.get("note") or "").strip()
                intent_ukw = _usage_kw(ir)
                intent_model = ir.get("model") or _current_model()
        except Exception as e:
            logger.warning("[agent] intent parse failed: %s", e)
        if not any(intent_els.values()):
            intent_note = "本地启发式解析（未配置在线模型或解析失败）"
            seg = [s.strip() for s in re.split(r'[，,。.；;、\n]', text) if s.strip()]
            if seg:
                intent_els["subject"] = seg[0]
            for kw in ("写实", "电影感", "胶片", "动漫", "赛博", "古风", "水墨", "霓虹", "暗黑", "清新", "梦幻"):
                if kw in text:
                    intent_els["style"] = kw
                    break
        n2 = S.add_node(conn, session_id, "意图解析", title="理解意图",
                        status="完成", content={"elements": intent_els, "note": intent_note},
                        round_no=round_no)
        ST.publish_node_update(session_id, n2, trace_id)
        _push_record(conn, session_id, S, ST, {
            "record_id": None, "type": S.REC_THINK,
            "summary": "意图解析：" + "、".join([v for v in intent_els.values() if v])[:160],
            "full_text": json.dumps(intent_els, ensure_ascii=False),
            "reasoning": (ir or {}).get("reasoning_content") or "",
            "node_id": n2["node_id"], "round_no": round_no,
            "model": intent_model, "duration_ms": intent_dur,
            "in_tokens": intent_ukw.get("in_tokens", 0),
            "out_tokens": intent_ukw.get("out_tokens", 0),
            "cache_hit_tokens": intent_ukw.get("cache_hit_tokens", 0),
        }, trace_id)
        # ---- 会话标题：首轮用「意图解析简要」自动填充（≤10 字）----
        # 仅在标题仍是默认占位（空 / 未命名创作）时写入，绝不覆盖用户已改的标题。
        if int(round_no or 0) <= 1:
            try:
                _cur_title = ((S.get_session_row(conn, session_id) or {}).get("title") or "").strip()
                if _cur_title in ("", "未命名创作"):
                    _auto = _auto_session_title(intent_els, intent_note, text)
                    if _auto:
                        S.update_session(conn, session_id, title=_auto)
                        logger.info("[agent] auto session title -> %s", _auto)
            except Exception as e:  # 标题失败不影响创作主线（CLOSE-02：明确告警不静默）
                logger.warning("[agent] auto session title failed: %s", e)

        srow = S.get_session_row(conn, session_id) or {}
        scope = _session_scope(conn, session_id)
        # 【技能运行时】先给 _act_ids 一个安全默认值：下方 except 分支也会用它来拼
        # 兜底 messages，不能让它处于未绑定状态（否则兜底路径自己抛 NameError）。
        _act_ids = [s for s in (S._safe_json(srow.get("activated_skills")) or [])
                    if isinstance(s, str) and s.strip()]
        # 【M2 2026-09-10】首轮也走记忆组装器：注入核心记忆 / pinned 笔记 / 历史摘要。
        # 首轮无历史，压缩为 no-op；build_messages 负责稳定前缀 + token 预算。
        try:
            from creative import memory as CM
            CM.ensure_memory_tables(conn)
            _act_ids = _activated_skill_ids(conn, S, session_id, srow)
            # 上一步已在 try 之外给出安全默认值，此处覆盖是「技能叠加层」的权威值。
            messages = CM.build_messages(
                conn, session_id,
                build_system_prompt(role_id=srow.get("role_id"), activated_skill_ids=_act_ids),
                [], _build_user_msg(mode, text, input_data),
                model=model, role_id=srow.get("role_id"))
        except Exception as e:
            logger.warning("[agent] memory build failed, fallback plain: %s", e)
            messages = [
                {"role": "system", "content": build_system_prompt(role_id=srow.get("role_id"), activated_skill_ids=_act_ids)},
                {"role": "user", "content": _build_user_msg(mode, text, input_data)},
            ]

        # 标准 AgentC：构建 AgentContext → 交给 CreativeAgent.run（2026-09-21 重构，推翻旧 _run_loop）
        ctx = AgentContext(
            trace_id=trace_id,
            project_id=str(srow.get("project_id") or session_id),
            params={
                "conn": conn,
                "session_id": session_id,
                "messages": messages,
                "stream": stream,
                "model": model,
                "round_no": round_no,
                "max_tokens": _scope_max_tokens(scope),
                # 同一 list 对象传入，run 内原地 append 后这里继续可用（旧 _run_loop 契约）
                "used_tags": used_tags,
                "missing_tags": missing_tags,
            },
        )
        loop = run_agent(ctx).data
        if loop.get("aborted"):
            _save_ctx(conn, session_id, S, messages, round_no)
            return _abort(conn, session_id, S, ST, trace_id,
                          loop.get("reason") or "用户中断")

        out = _finish(conn, session_id, loop["final_text"], loop["final_ukw"],
                      loop["final_dur"], round_no, used_tags, missing_tags,
                      loop["tool_calls"], S, ST, trace_id, scope=scope)
        _save_ctx(conn, session_id, S, messages, round_no)
        S.update_session(conn, session_id, status=S.STATUS_DONE)
        # M6 自动提炼：创作完成时把关键设定抽取进核心记忆（best-effort，失败不阻断）
        _extract_memory_best_effort(conn, session_id)
        ST.publish_session_done(session_id, S.STATUS_DONE, trace_id)
        return out

    except Exception as e:
        logger.exception("[agent] creation failed session=%s", session_id)
        try:
            S.update_session(conn, session_id, status=S.STATUS_ABORTED)
            ST.publish_session_done(session_id, S.STATUS_ABORTED, trace_id)
        except Exception:
            logger.exception("[agent] mark aborted failed")
        _extract_memory_best_effort(conn, session_id)
        return {"error": str(e)[:300]}
    finally:
        _clear_stop(session_id)
        # 【技能运行时】一次性技能消费：无论成功/失败/中断都清（官方「只生效一轮」）
        try:
            from creative import skill_runtime as _SR
            _SR.clear_one_shot(conn, session_id)
        except Exception:
            pass
        if own:
            conn.close()


def refine_creation(session_id, follow_up_text, conn=None, stream=False, model=None):
    """多轮迭代·追问润色：在同一会话内基于上一轮上下文再跑一轮（手册 §3）。

    与 start_creation 的区别（方案 B 核心）：
      · **不重跑**主题输入 / 意图解析（已有上下文，Nano Banana 2 / ChatGPT 范式）；
      · 把追问作为新的 user 消息追加到已持久化的 agent 工作记忆（ctx_json）之上；
      · 新一轮节点/记录带 round_no，追加到同一会话，历史轮次不丢（可切回看）。

    返回产出 dict（同 start_creation）；异常落「中断」并记日志（CLOSE-02）。
    """
    from db import get_conn
    from creative import sessions as S
    from creative import stream as ST
    from creative import tools as T
    from creative.llm import chat

    own = conn is None
    if own:
        conn = get_conn()

    text = (follow_up_text or "").strip()
    trace_id = ST.new_trace_id()
    used_tags, missing_tags = [], []

    try:
        S.ensure_session_tables(conn)
        row = S.get_session_row(conn, session_id)
        if not row:
            logger.warning("[agent] refine on missing session=%s", session_id)
            return {"error": "会话不存在"}
        # 【技能运行时】追问同样支持 `/skill_id` 斜杠触发（官方 fork-turn 语义）
        text = _slash_skill_prepare(conn, S, session_id, text, round_no=round_no)[1]
        # 追问轮次：
        #   · 有 ctx_json（本功能上线后/真实可用的会话）→ round_no 权威，直接 +1；
        #   · 无 ctx_json（真·旧会话，本功能上线前）= 旧代码首轮写 0，且前端把
        #     0/空 当第 1 轮显示。若直接 0+1=1 会与旧会话首轮节点撞号 → 先用
        #     max(base,1) 把 0 视为「已完成第 1 轮」再 +1，得 2，与显示上的第 2 轮对齐。
        # 区分依据：ctx_json 是否存在（_rebuild_ctx 也以此判定旧会话）。
        base = int(row.get("round_no") or 0)
        has_ctx = bool(S.get_agent_ctx(conn, session_id))
        round_no = (base + 1) if has_ctx else (max(base, 1) + 1)
        S.update_session(conn, session_id, status=S.STATUS_RUNNING)
        _clear_stop(session_id)

        # ---- 恢复上下文（ctx_json 缺失的旧会话 → 从会话内容重建，保证可用）----
        srow = S.get_session_row(conn, session_id) or {}
        scope = _session_scope(conn, session_id)
        raw = S.get_agent_ctx(conn, session_id) or _rebuild_ctx(conn, session_id, S)
        if not raw:
            raw = [{"role": "system",
                    "content": build_system_prompt(role_id=srow.get("role_id"), activated_skill_ids=_activated_skill_ids(conn, S, session_id, srow))}]
        # 【M2 2026-09-10】先压缩（旧轮次摘要化，失败自动降级为窗口截断），
        # 再走记忆组装器注入核心记忆 / 摘要 / pinned 笔记 —— 根治多轮失忆。
        try:
            from creative import memory as CM
            CM.ensure_memory_tables(conn)
            kept, cinfo = CM.maybe_compact(conn, session_id, raw, round_no, model=model)
            if cinfo.get("compacted"):
                logger.info("[agent] ctx compacted session=%s dropped=%d",
                            session_id, cinfo.get("dropped", 0))
            hist = CM.strip_memory_blocks(kept)
            sys_prompt = (hist[0]["content"] if hist and hist[0].get("role") == "system"
                          else build_system_prompt(role_id=srow.get("role_id"), activated_skill_ids=_activated_skill_ids(conn, S, session_id, srow)))
            hist_body = hist[1:] if hist and hist[0].get("role") == "system" else hist
            messages = CM.build_messages(conn, session_id, sys_prompt, hist_body,
                                         REFINE_USER_TPL % text, model=model,
                                         role_id=srow.get("role_id"))
        except Exception as e:
            logger.warning("[agent] memory build failed, fallback raw ctx: %s", e)
            messages = raw
            messages.append({"role": "user", "content": REFINE_USER_TPL % text})

        # ---- 追问本身就是一条「用户」记录（思考流可见，带轮次）----
        _push_record(conn, session_id, S, ST, {
            "record_id": None, "type": S.REC_USER,
            "summary": "追问（第 %d 轮）：%s" % (round_no, text[:160]),
            "full_text": text, "round_no": round_no,
        }, trace_id)

        # 标准 AgentC：构建 AgentContext → 交给 CreativeAgent.run（2026-09-21 重构，推翻旧 _run_loop）
        ctx = AgentContext(
            trace_id=trace_id,
            project_id=str(srow.get("project_id") or session_id),
            params={
                "conn": conn,
                "session_id": session_id,
                "messages": messages,
                "stream": stream,
                "model": model,
                "round_no": round_no,
                "max_tokens": _scope_max_tokens(scope),
                # 同一 list 对象传入，run 内原地 append 后这里继续可用（旧 _run_loop 契约）
                "used_tags": used_tags,
                "missing_tags": missing_tags,
            },
        )
        loop = run_agent(ctx).data
        if loop.get("aborted"):
            _save_ctx(conn, session_id, S, messages, round_no)
            return _abort(conn, session_id, S, ST, trace_id,
                          loop.get("reason") or "用户中断")

        out = _finish(conn, session_id, loop["final_text"], loop["final_ukw"],
                      loop["final_dur"], round_no, used_tags, missing_tags,
                      loop["tool_calls"], S, ST, trace_id, scope=scope)
        _save_ctx(conn, session_id, S, messages, round_no)
        S.update_session(conn, session_id, status=S.STATUS_DONE)
        # M6 自动提炼（best-effort，中断/完成/异常统一收口到 _extract_memory_best_effort）
        _extract_memory_best_effort(conn, session_id)
        ST.publish_session_done(session_id, S.STATUS_DONE, trace_id)
        return out

    except Exception as e:
        logger.exception("[agent] refine failed session=%s", session_id)
        try:
            S.update_session(conn, session_id, status=S.STATUS_ABORTED)
            ST.publish_session_done(session_id, S.STATUS_ABORTED, trace_id)
        except Exception:
            logger.exception("[agent] mark aborted failed")
        _extract_memory_best_effort(conn, session_id)
        return {"error": str(e)[:300]}
    finally:
        _clear_stop(session_id)
        # 【技能运行时】一次性技能消费：无论成功/失败/中断都清（官方「只生效一轮」）
        try:
            from creative import skill_runtime as _SR
            _SR.clear_one_shot(conn, session_id)
        except Exception:
            pass
        if own:
            conn.close()


def run_refine_async(session_id, follow_up_text, stream=False, model=None):
    """后台线程启动追问润色（>3 秒操作必须实时进度，端点立即返回）。"""
    t = threading.Thread(
        target=refine_creation,
        args=(session_id, follow_up_text, None, stream, model),
        name="creative-refine-%s" % session_id[:8],
        daemon=True,
    )
    t.start()
    return t


def can_refine(conn, session_id, force=False):
    """是否允许追问润色。返回 (ok: bool, reason: str)。

    规则：会话存在；状态为「已完成」或「中断」（进行中禁止，避免与首轮冲突）；
    轮次未超 MAX_REFINE_ROUNDS。端点与单测共用同一判定，避免两套逻辑漂移。

    force=True（手册 §6.6 / M6）：达轮次上限时仍放行「仍要追问」入口——
    因已有滚动摘要压缩兜底（maybe_compact），超限不再强制禁止；返回 (True, 软提示)。
    默认 force=False 保持硬上限（保护多轮失忆修复，test_can_refine_guards 依赖此不变式）。
    """
    from creative import sessions as S
    row = S.get_session_row(conn, session_id)
    if not row:
        return False, "会话不存在"
    status = row.get("status")
    if status == S.STATUS_RUNNING:
        return False, "创作进行中，请等待完成或点「停止」后再追问"
    if status not in (S.STATUS_DONE, S.STATUS_ABORTED):
        return False, "请先完成一次创作再追问（当前状态：%s）" % status
    if int(row.get("round_no") or 0) >= MAX_REFINE_ROUNDS:
        if force:
            # 手册 §6.6：达上限仍保留「仍要追问」入口（有压缩兜底，不再强制禁止）
            return True, ("已达 %d 轮，仍要追问将持续压缩旧轮次（已有摘要会自动带入），"
                          "上下文可能变长" % MAX_REFINE_ROUNDS)
        return False, "已达追问轮次上限（%d 轮），请「＋新创作」另起会话" % MAX_REFINE_ROUNDS
    return True, ""


# ----------------------------------------------------------------------
# 内部工具
# ----------------------------------------------------------------------
def _next_round(conn, session_id, S):
    """本轮次序号 = 会话已完成轮次 + 1（首轮为 1）。"""
    row = S.get_session_row(conn, session_id) or {}
    return int(row.get("round_no") or 0) + 1


def _save_ctx(conn, session_id, S, messages, round_no):
    """持久化 agent 工作记忆（多轮追问续写的基石）。失败不阻断主流程但记日志。

    【M2 2026-09-10】回存前先剥离本轮注入的记忆块（core/notes/summary/recall，
    带 `_mem` 标记），否则每轮都会把核心记忆与摘要重复叠加进 ctx_json，
    导致上下文指数膨胀、token 翻倍。
    """
    try:
        from creative import memory as CM
        raw = CM.strip_memory_blocks(messages)
    except Exception:
        raw = messages
    try:
        S.save_agent_ctx(conn, session_id, raw, round_no=round_no)
    except Exception:
        logger.exception("[agent] save ctx failed session=%s", session_id)


def _rebuild_ctx(conn, session_id, S):
    """ctx_json 缺失（本功能上线前的旧会话）时，从会话内容重建最小可用上下文。

    重建内容：system prompt + 原始主题 user 消息 + 上一轮最终 JSON（若有）。
    保证老会话也能直接追问，无需重跑首轮。
    """
    row = S.get_session_row(conn, session_id) or {}
    inp = row.get("input")
    if isinstance(inp, str):
        try:
            inp = json.loads(inp)
        except Exception:
            inp = {}
    text = ((inp or {}).get("text") or "").strip()
    msgs = [{"role": "system", "content": build_system_prompt(role_id=row.get("role_id"), activated_skill_ids=S._safe_json(row.get("activated_skills")) or [])}]
    if text:
        msgs.append({"role": "user",
                     "content": _build_user_msg(row.get("mode") or "主题", text, inp or {})})
    prev = None
    for n in S.list_nodes(conn, session_id):
        cs = n.get("content_snapshot") or {}
        if n.get("node_type") == "提示词产出" and (cs.get("prompt_en") or cs.get("prompt_zh")):
            prev = cs
    if prev:
        msgs.append({"role": "assistant",
                     "content": json.dumps(prev, ensure_ascii=False)})
    return msgs


def _scope_max_tokens(scope):
    """按创作角色决定最终输出 max_tokens。剧本/分镜结构复杂，需更多 token 完成 JSON。"""
    return 6000 if scope in (SCOPE_SCRIPT, SCOPE_PLAN) else 2400


_FENCE_BLOCK_RE = re.compile(r"```[^\n]*\n([\s\S]*?)```")
_EN_MARK_RE = re.compile(r"(英文提示词|英文\s*prompt|english\s*prompt)", re.I)
_NEG_MARK_RE = re.compile(r"(负向|负面|negative)", re.I)
_ZH_MARK_RE = re.compile(r"(中文对照|中文|对照)")
_GROUP_MARK_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮]")


def _card_clean(s):
    """去掉 markdown 标记与首尾空白，得到可读单行（用于识别小标题/说明行）。"""
    return re.sub(r"^[\s>*#\-•]+|[\s*]+$", "", (s or "").strip())


def _pick_zh(after):
    """从代码块之后的文本取中文说明：「中文对照：」优先，其次首个非标记段落。"""
    if not after:
        return ""
    lines = after.splitlines()
    for idx, raw in enumerate(lines):
        c = _card_clean(raw)
        if not c:
            continue
        m = _ZH_MARK_RE.search(c)
        if m:
            rest = c[m.end():].lstrip("：: ，,、").strip()
            if rest:
                return rest
            for nxt in lines[idx + 1:]:
                nc = _card_clean(nxt)
                if nc and not _NEG_MARK_RE.search(nc):
                    return nc
            return ""
    for raw in lines:
        c = _card_clean(raw)
        if not c:
            continue
        if _NEG_MARK_RE.search(c) or _GROUP_MARK_RE.search(c) or _EN_MARK_RE.search(c):
            continue
        return c
    return ""


def _extract_prompt_groups(text):
    """从模型「自由作答」的文本里确定性提取多组提示词（画面卡的派生来源）。

    软约定（见 SCOPE_IMAGE 契约）：小标题 →「英文提示词」→ ``` 代码块 →「中文对照：…」；
    负面词用「负向提示词：」+ 代码块。解析不出返回 []（调用方降级为整段文本）。
    返回 [{"title", "en", "zh", "negative"}]。
    """
    if not text or "```" not in text:
        return []
    blocks = list(_FENCE_BLOCK_RE.finditer(text))
    if not blocks:
        return []
    groups, global_negative = [], ""
    prev_end = 0
    for i, m in enumerate(blocks):
        body = (m.group(1) or "").strip()
        if body:
            gap_lines = [c for c in (_card_clean(x) for x in text[prev_end:m.start()].splitlines()) if c]
            marker = gap_lines[-1] if gap_lines else ""
            if _NEG_MARK_RE.search(marker):
                global_negative = body  # 「负向提示词」代码块：作负面词，不单独成组
            else:
                title = ""
                for ln in reversed(gap_lines):
                    if _EN_MARK_RE.search(ln):
                        continue
                    title = ln
                    break
                title = _EN_MARK_RE.sub("", title).strip("：: ")
                after_end = blocks[i + 1].start() if i + 1 < len(blocks) else len(text)
                zh = _pick_zh(text[m.end():after_end])
                groups.append({"title": title, "en": body, "zh": zh, "negative": ""})
        prev_end = m.end()
    if not groups:
        return []
    if not global_negative:  # 行内负面词（无代码块）：负向提示词：xxx
        mm = re.search(r"(?:负向提示词|负面提示词|negative)\s*[:：]\s*(.+)", text, re.I)
        if mm:
            global_negative = mm.group(1).strip()
    if global_negative:
        for g in groups:
            g["negative"] = global_negative
    return groups


def _fallback_logline(text, limit=160):
    """兜底梗概：剥掉 ```json 代码块与裸 JSON 行，取首个段落并限长。

    **绝不能再把整篇回答塞进 logline**：前端剧本卡会把「梗概」原样铺开，
    2026-09-17 真实事故是 4258 字全文（连里面的原始 JSON 一起）被渲染成 2015px 巨物，
    向上弹出的面板直接盖住整个思考流，用户看到的就是「一坨不知道啥玩意」。
    """
    s = re.sub(r"```[\s\S]*?```", "\n", str(text or ""))
    keep = []
    for ln in s.splitlines():
        t = ln.strip()
        if not t:
            if keep:
                keep.append("")
            continue
        # 跳过裸 JSON 行（模型漏写围栏时）
        if t[0] in '{}[]' or t.startswith('"') or t.startswith('//'):
            continue
        keep.append(t)
    para = ""
    for blk in "\n".join(keep).split("\n\n"):
        b = blk.strip()
        if b:
            para = b
            break
    para = re.sub(r"^#+\s*", "", para)
    para = para.replace("**", "").replace("__", "")
    para = re.sub(r"^\s*[-*+]\s+", "", para)
    para = re.sub(r"^[-—=]{3,}\s*", "", para)
    para = re.sub(r"\s+", " ", para).strip()
    if len(para) > limit:
        para = para[:limit - 1].rstrip() + "…"   # 含省略号后总长不超过 limit
    return para


def _clean_logline(logline, limit=200):
    """模型偶尔把整篇回答（含 JSON 块）塞进 logline 字段 —— 超长就退回首段。"""
    s = (logline or "").strip()
    if len(s) > limit:
        s = _fallback_logline(s, limit)
    return s


def _parse_output(final_text, scope, used_tags, missing_tags):
    """按角色 scope 把模型最终文本解析成结构化产出 dict。

    模型守约输出 JSON 时直接取字段；未守约（返回散文）时退化为整段文本，
    避免白跑一趟（CLOSE-02：不静默吞，记日志）。
    """
    parsed = _extract_json(final_text)
    if not isinstance(parsed, dict):
        # 模型自由作答时 _extract_json 可能抽到 JSON 数组/标量（正文里出现 [...] 等），
        # 统一兜底成 dict，否则下游 parsed.get 会抛 AttributeError 把整次创作打成 500。
        parsed = {}

    # 【技能运行时·2026-09-28】官方 Agent Skill 协议的「本轮生效技能」声明与追问引导。
    # 只旁路新增两个键，三个 scope 的既有字段一字不改（无创）。
    _sr_used = [str(s).strip() for s in (parsed.get("used_skills") or [])
                if isinstance(s, str) and str(s).strip()][:16]
    try:
        from creative import skill_runtime as _SR
        _sr_qa = _SR.extract_quick_actions(parsed)
    except Exception as _e:   # CLOSE-02：不静默吞，落日志且不影响成品解析
        logger.warning("[agent] quick_actions extract failed: %s", _e)
        _sr_qa = []

    if scope == SCOPE_SCRIPT:
        logline = _clean_logline(parsed.get("logline"))
        if not logline and not (parsed.get("scenes") or parsed.get("beats")):
            # 结构化数据没解析出来：梗概只能退化成「回答首段」（绝不是整篇回答）。
            logline = _fallback_logline(final_text)
            logger.warning("[agent] script output is not JSON, fallback to first paragraph")
        res = {
            "logline": logline,
            "beats": parsed.get("beats") or [],
            "scenes": parsed.get("scenes") or [],
            "characters": parsed.get("characters") or [],
            "used_tags": used_tags or parsed.get("used_tags") or [],
            "missing_tags": missing_tags or parsed.get("missing_tags") or [],
        }
    elif scope == SCOPE_PLAN:
        logline = _clean_logline(parsed.get("logline"))
        if not logline and not (parsed.get("shots") or []):
            logline = _fallback_logline(final_text)
            logger.warning("[agent] plan output is not JSON, fallback to first paragraph")
        res = {
            "logline": logline,
            "shots": parsed.get("shots") or [],
            "used_tags": used_tags or parsed.get("used_tags") or [],
            "missing_tags": missing_tags or parsed.get("missing_tags") or [],
        }
    else:
        # 默认 / image：画面提示词卡 —— 从模型「自由回答」里派生整理，不强制模型套 JSON。
        # ① 模型仍返回旧 JSON（向后兼容）→ 直接用字段；
        # ② 模型自由作答 → 按 ``` 代码块约定确定性提取多组（组数不限）。
        # ⚠️ 这三个分支必须保持 elif/else 互斥：早期版本把三处都写成裸赋值导致
        #    图像分支逻辑无条件执行、把剧本/分镜结果覆盖成画面卡（KeyError: logline）。
        groups = []
        if parsed.get("prompt_en") or parsed.get("prompt_zh"):
            neg = (parsed.get("negative") or "").strip()
            groups.append({
                "title": "",
                "en": (parsed.get("prompt_en") or "").strip(),
                "zh": (parsed.get("prompt_zh") or "").strip(),
                "negative": neg,
            })
            for v in (parsed.get("variants") or []):
                vs = str(v).strip()
                if vs:
                    groups.append({"title": "", "en": vs, "zh": "", "negative": neg})
        if not groups:
            groups = _extract_prompt_groups(final_text)
        answer = final_text.strip()
        if groups:
            head = groups[0]
            prompt_zh = head.get("zh") or ""
            prompt_en = head.get("en") or ""
            negative = head.get("negative") or ""
            variants = [g["en"] for g in groups[1:] if g.get("en")]
        else:
            # 模型没按约定包代码块：整段作为聊天回答，卡片降级展示（不静默吞）
            prompt_zh, prompt_en, negative, variants = answer, "", "", []
            if answer:
                logger.warning("[agent] image output: no fenced prompt block found, card degraded to raw text")
        # used_tags 需在「全部组」的文本里出现过才算真用了（防检索命中倒灌）
        joined_zh = "\n".join(g.get("zh") or "" for g in groups) or prompt_zh
        joined_en = "\n".join(g.get("en") or "" for g in groups) or prompt_en
        raw_used = list(used_tags or []) + list(parsed.get("used_tags") or [])
        res = {
            "answer": answer,
            "groups": groups,
            "prompt_zh": prompt_zh,
            "prompt_en": prompt_en,
            "negative": negative,
            "variants": variants,
            "used_tags": _filter_used_tags(raw_used, joined_zh, joined_en),
            "missing_tags": missing_tags or parsed.get("missing_tags") or [],
        }

    # 技能运行时两键统一挂在末尾（三个 scope 走同一出口，不分散改三处）
    res["used_skills"] = _sr_used
    res["quick_actions"] = _sr_qa
    return res


def _tag_in_text(token, text):
    """整词边界匹配：避免 'cinema' 误中 'cinematic'、'电影感' 误中 '电影脸'。"""
    if not token or not text:
        return False
    return re.search(r"(?i)\b" + re.escape(token) + r"\b", text) is not None


def _filter_used_tags(used_tags, prompt_zh, prompt_en):
    """剔除「词库检索命中全量倒灌」造成的 used_tags 污染：只保留真正出现在
    提示词里的词条（en 整词命中 prompt_en 或 zh 整词命中 prompt_zh）。

    根因：_run_loop 中每次 search_dictionary 命中会把该 query 的全部 hits 追加进
    used_tags（如查「巨物」命中「物件悬浮/物体重叠/静物」），其中大量与最终提示词
    无关；若不过滤直接落库，会污染「已用词条」统计与词库进化。过滤同时合并模型
    最终 JSON 里的 used_tags（两者取并集再去重），避免互相覆盖。
    """
    if not used_tags:
        return []
    zh = (prompt_zh or "").lower()
    en = (prompt_en or "").lower()
    seen, out = set(), []
    for t in used_tags:
        if not isinstance(t, dict):
            continue
        z = (t.get("zh") or "").strip()
        e = (t.get("en") or "").strip().lower()
        if not z and not e:
            continue
        # 必须真实出现在提示词里才算「已用」；两语言都不出现则丢弃
        if not (_tag_in_text(e, en) or _tag_in_text(z, zh)):
            continue
        key = (z, e)
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def _session_scope(conn, session_id):
    """从会话绑定的 role_id 解析角色 scope；拿不到一律回退 image（向后兼容）。"""
    try:
        from creative import sessions as S
        srow = S.get_session_row(conn, session_id) or {}
        role_id = srow.get("role_id")
        if role_id:
            from creative import roles as ROLES
            role = ROLES.get_role(conn, role_id)
            if role and role.get("scope") in (SCOPE_IMAGE, SCOPE_SCRIPT, SCOPE_PLAN):
                return role["scope"]
    except Exception as e:  # pragma: no cover
        logger.warning("[agent] _session_scope failed: %s", e)
    return SCOPE_IMAGE


def _finish(conn, session_id, final_text, final_ukw, final_dur, round_no,
            used_tags, missing_tags, tool_calls_used, S, ST, trace_id,
            scope=SCOPE_IMAGE):
    """产出「提示词产出」节点 + 「输出」记录（首轮创作与追问润色共用）。

    scope 决定节点标题与产出结构：image→画面提示词 / script→剧本结构 / plan→分镜脚本。
    """
    out = _parse_output(final_text, scope, used_tags, missing_tags)
    out["tool_calls"] = tool_calls_used
    out["round"] = round_no
    out["model"] = final_ukw.get("model") or _current_model()
    out["scope"] = scope

    # ---- Phase 3：生成结果存为文件（对标自由画布 file_entity；Markdown 主文件 + JSON 原始）----
    # 双写 Markdown（人可直读剧本/分镜/提示词，前端「📖 查看」侧边栏 + 下载）与 JSON（原始结构化），
    # 均原子落盘到 outputs/workbench/{session_id}/；不改 DB 列，file_* 注入 out 随节点
    # content_snapshot 自动下发前端。
    try:
        _oid = S._uid("co")
        _rel = S.write_output_file(session_id, _oid, out)
        out["file_entity_id"] = _oid
        out["file_path"] = _rel                                  # Markdown（主文件）
        out["file_json_path"] = _rel[:-3] + ".json"              # 原始结构化数据
    except Exception as _fe:
        logger.warning("[agent._finish] write output file failed (non-fatal): %s", _fe)
        out.pop("file_entity_id", None)
        out.pop("file_path", None)
        out.pop("file_json_path", None)

    title = {SCOPE_IMAGE: "画面提示词", SCOPE_SCRIPT: "剧本结构",
             SCOPE_PLAN: "分镜脚本"}.get(scope, "成品")

    node = S.add_node(conn, session_id, "提示词产出", title=title,
                      status="完成", content=out, round_no=round_no)
    ST.publish_node_update(session_id, node, trace_id)
    rec = S.add_record(conn, session_id, S.REC_OUTPUT,
                       summary="产出完成（第 %d 轮 · 命中 %d 词 / 缺 %d 词）"
                               % (round_no, len(out.get("used_tags", [])),
                                  len(out.get("missing_tags", []))),
                       full_text=json.dumps(out, ensure_ascii=False),
                       node_id=node["node_id"], tool_data=out,
                       model=out["model"], duration_ms=final_dur,
                       round_no=round_no,
                       in_tokens=final_ukw.get("in_tokens", 0),
                       out_tokens=final_ukw.get("out_tokens", 0),
                       cache_hit_tokens=final_ukw.get("cache_hit_tokens", 0),
                       trace_id=trace_id)
    _push_record(conn, session_id, S, ST, rec, trace_id)
    _skill_hook(conn, session_id, S, ST, out, round_no, trace_id)
    return out


def _skill_hook(conn, session_id, S, ST, out, round_no, trace_id):
    """【技能运行时·2026-09-28】把本轮生效的技能落到思考流 + 抽产物 + 记用量。

    对齐官方：``used_skills`` → thinking 步可回溯的技能执行；``output_artifacts`` →
    可定位可连线的产物；``skill_budget`` → 用量统计。

    无创性：全部旁路。① 无 ``used_skills`` 时直接返回（既有会话零变化）；
    ② 任何异常都只告警不阻断（成品已落库、节点已建，技能埋点失败不影响创作主线）。
    """
    used = [s for s in (out.get("used_skills") or []) if isinstance(s, str) and s.strip()]
    if not used:
        return
    try:
        from creative import skill_runtime as SR
        names = []
        try:
            from db import get_conn
            from creative import skills as CS
            c0 = get_conn()
            try:
                names = [((CS.get_skill(c0, s) or {}).get("name") or s) for s in used]
            finally:
                c0.close()
        except Exception:
            names = list(used)
        rec = S.add_record(
            conn, session_id, S.REC_SKILL,
            summary="技能生效：%s" % "、".join(names)[:200],
            full_text=json.dumps({"used_skills": used, "names": names,
                                  "round_no": int(round_no or 0)}, ensure_ascii=False),
            round_no=round_no, trace_id=trace_id)
        ST.publish_record_append(session_id, rec, trace_id)
        # 官方 output_artifacts：只抽契约内键，契约外一律不取（既有输出字段不变）
        got = SR.extract_artifacts(conn, session_id, used, out, round_no=round_no)
        if got:
            logger.info("[agent] skill artifacts saved session=%s skills=%s",
                        session_id, ",".join(sorted(got.keys())))
        # 官方 skill_budget 用量（幂等键 project+skill+day）
        for sid in used:
            SR.bump_budget(conn, sid)
        out["skill_artifacts"] = got
        # 产物回填到「技能」记录里，前端卡片可直接点开（不额外多拉一次接口）
        try:
            S.update_record(conn, rec["record_id"],
                            full_text=json.dumps({"used_skills": used, "names": names,
                                                  "round_no": int(round_no or 0),
                                                  "artifacts": got}, ensure_ascii=False))
        except Exception as e:
            logger.warning("[agent] skill record backfill failed: %s", e)
    except Exception as e:   # CLOSE-02：不静默吞，但绝不阻断成品
        logger.warning("[agent] skill hook failed session=%s: %s", session_id, e)


def run_creation_async(session_id, mode="主题", input_data=None, stream=False,
                       model=None):
    """后台线程启动创作（>3 秒操作必须有实时进度，端点立即返回）。

    stream=True 时：主 chat 轮次走 chat_stream 生成器，边生成边推 WS
    record_update，前端思考流实时刷新（开发手册 0.4 实时进度铁律）。

    返回 threading.Thread（便于测试 join）。
    """
    t = threading.Thread(
        target=start_creation,
        args=(session_id, mode, input_data, None, stream, model),
        name="creative-agent-%s" % session_id[:8],
        daemon=True,
    )
    t.start()
    return t


# ----------------------------------------------------------------------
# 内部工具
# ----------------------------------------------------------------------
def _extract_memory_best_effort(conn, session_id):
    """会话终态（完成 / 中断 / 异常）统一触发核心记忆自动提炼（best-effort，绝不阻断）。

    【修复·2026-09-11】原先只在 STATUS_DONE（成功完成）时提炼记忆，导致「对话结束」
    （用户点⏹停止 → 中断 / 在线模型 429 额度耗尽 → 中断 / 生成异常 → 中断）完全不写记忆，
    用户体感"对话结束后没更新记忆"。现统一在 _abort 与异常分支也触发，让任意终态都尝试沉淀。
    失败（如模型仍 429）静默跳过并打 WARNING（CLOSE-02），不阻断主流程。
    """
    try:
        from creative import memory as CM
        n = CM.auto_extract_core(conn, session_id)
        if n:
            logger.info("[agent] memory auto-extracted session=%s facts=%d", session_id, n)
    except Exception as e:
        logger.warning("[agent] auto extract core failed: %s", e)
    try:
        from creative import memory as CM
        m = CM.auto_extract_notes(conn, session_id)
        if m:
            logger.info("[agent] notes auto-extracted session=%s notes=%d", session_id, m)
    except Exception as e:
        logger.warning("[agent] auto extract notes failed: %s", e)


def _abort(conn, session_id, S, ST, trace_id, reason):
    """中断：已完成的节点/记录保留，状态标"中断"（手册 10.1①）。

    同时把原因写进思考流并随 WS 下发——否则前端只会看到状态变「中断」，
    用户完全不知道为什么（"点了没反应"，违反 CLOSE-02 禁止静默吞异常）。
    """
    # 对话结束（中断）也尝试沉淀核心记忆（修复：原先仅在成功完成时提炼）。
    _extract_memory_best_effort(conn, session_id)
    S.update_session(conn, session_id, status=S.STATUS_ABORTED)
    try:
        S.add_record(conn, session_id, S.REC_DECISION,
                     summary=("⚠ 中断：" + reason)[:500], full_text=reason,
                     trace_id=trace_id)
    except Exception:
        logger.exception("[agent] write abort record failed")
    ST.publish_session_done(session_id, S.STATUS_ABORTED, trace_id, reason=reason)
    logger.info("[agent] session %s aborted: %s", session_id, reason)
    return {"aborted": True, "reason": reason}


def _llm_failure_reason():
    """把 chat() 失败翻译成用户看得懂的原因（含平台原始错误体摘要）。"""
    detail = ""
    try:
        from creative.llm import last_error
        detail = (last_error() or "").strip()
    except Exception:
        detail = ""
    base = "在线模型未响应"
    if not detail:
        return base
    if "429" in detail or "SetLimitExceeded" in detail:
        base = "在线模型额度受限（429）：该模型推理上限已到，请在控制台调整额度或关闭「安全体验模式」后重试"
    elif "401" in detail or "Authentication" in detail:
        base = "在线模型鉴权失败（401）：请在「设置 → 在线 LLM」检查 API Key"
    elif "404" in detail or "NotFound" in detail or "InvalidEndpointOrModel" in detail:
        base = "在线模型不可用（404）：模型名不存在或该账号无权限，请在设置页更换模型"
    elif "timeout" in detail.lower() or "超时" in detail:
        base = "在线模型调用超时"
    return base + "\n\n原始错误：" + detail[:300]


def _push_record(conn, session_id, S, ST, rec, trace_id):
    """落库后推 WS；若调用方已 add_record 则直接用其返回值。"""
    if not rec.get("record_id"):
        rec = S.add_record(conn, session_id, rec.get("type"),
                           summary=rec.get("summary"),
                           full_text=rec.get("full_text") or "",
                           reasoning=rec.get("reasoning") or "",
                           node_id=rec.get("node_id"),
                           duration_ms=rec.get("duration_ms") or 0,
                           model=rec.get("model") or "",
                           in_tokens=rec.get("in_tokens") or 0,
                           out_tokens=rec.get("out_tokens") or 0,
                           cache_hit_tokens=rec.get("cache_hit_tokens") or 0,
                           round_no=rec.get("round_no") or 0,
                           trace_id=trace_id)
    ST.publish_record_append(session_id, rec, trace_id)
    return rec


def _usage_kw(msg):
    """从 chat() 返回的 message 抽出 token 指标 + 实际模型 dict（对齐 OpenAI usage 标准）。

    字段：in_tokens=prompt_tokens, out_tokens=completion_tokens,
    cache_hit_tokens=prompt_tokens_details.cached_tokens（Ark/deepseek 同源）；
    model=响应里的实际模型（用于产出记录标注「真正产出该结果的模型」，
    【2026-09-15】与流式路径 align：产出记录 model 必须是响应模型而非全局配置模型，
    否则会话级模型覆盖时产出标注会显示错）。
    缺字段一律记 0/空串，命中率由 sessions.add_record 计算，绝不编造。
    """
    if not msg:
        return {"in_tokens": 0, "out_tokens": 0, "cache_hit_tokens": 0, "model": ""}
    try:
        u = (msg.get("usage") or {})
        details = (u.get("prompt_tokens_details") or {}) if isinstance(u.get("prompt_tokens_details"), dict) else {}
        return {
            "in_tokens": int(u.get("prompt_tokens") or 0),
            "out_tokens": int(u.get("completion_tokens") or 0),
            "cache_hit_tokens": int(details.get("cached_tokens") or 0),
            "model": (msg.get("model") or ""),
        }
    except Exception:
        return {"in_tokens": 0, "out_tokens": 0, "cache_hit_tokens": 0, "model": ""}


def _build_user_msg(mode, text, input_data):
    if mode == "看图":
        return ("请根据这张图片的描述进行画面企划：\n%s\n%s"
                % (text, (input_data.get("image_desc") or "")))
    if mode == "自由":
        return "请自由发挥一个画面企划（用户未提供明确主题）。\n%s" % text
    return "创作主题：%s" % text


def _summarize(content, limit=60):
    """摘要（决策②）：首句截取；导演提炼在 M4-2 追加。"""
    s = (content or "").strip().replace("\n", " ")
    if not s:
        return ""
    first = re.split(r"[。！？!?\n]", s)[0]
    return (first or s)[:limit]


def _final_record_payload(content, reasoning, is_final):
    """决定一条「思考」记录里该给用户看什么 → (summary, full_text)。

    【聊天/成品解耦·2026-09-16】流式与非流式两条路径共用，禁止各写一份：
      · 收尾轮（is_final）且 content 是**自由作答**（非 JSON）→ 这就是 AI 给用户的回答：
        full_text=完整回答（思考流里当聊天内容展示），summary=回答首句。
        推理链只放 reasoning 字段（展开「模型思考过程」可见），**绝不顶替回答**——
        否则用户只看到英文 CoT，会以为"没变化/乱码"。
      · 收尾轮且 content 是 JSON（剧本/分镜/旧画面卡格式）→ full_text 留空，
        不把 raw JSON 当「思考过程」展示。
      · 中间轮（带 tool_calls）→ 优先 reasoning（推理链），其次 content。
    """
    looks_json = (content or "").lstrip()[:1] in ("{", "[")
    prose_final = bool(is_final) and not looks_json and bool((content or "").strip())
    if prose_final:
        # 摘要里剔除 ``` 代码块，避免「```」出现在思考流卡片标题上
        plain = _FENCE_BLOCK_RE.sub("…", content or "")
        return (_summarize(plain) or "（空）"), content
    if (reasoning or "").strip():
        return _summarize(reasoning), reasoning
    return (_summarize(content) or "（空）"), ("" if is_final else content)


#: 会话标题自动填充的长度上限（用户要求「10 个字以内」）
SESSION_AUTO_TITLE_LIMIT = 10


def _auto_session_title(intent_els, intent_note="", fallback_text=""):
    """用首次「意图解析」要素拼一个 ≤10 字的会话标题（默认标题占位符时启用）。

    取「主体 + 场景」最能概括一次创作；缺失时退化为 note，再退化为主题原文。
    仅做轻度去标点，不做语义改写（标题之后可由用户手动改，改时要确认）。
    """
    els = intent_els or {}
    cand = "".join([(els.get("subject") or "").strip(),
                    (els.get("scene") or "").strip()])
    if not cand:
        cand = (els.get("action") or "").strip() + (els.get("style") or "").strip()
    if not cand:
        cand = (intent_note or "").strip()
    if not cand:
        cand = (fallback_text or "").strip()
    cand = re.sub(r"[\s，,。.；;、:：/\\|（）()\[\]【】\"'“”‘’!！?？~～-]+", "", cand)
    return cand[:SESSION_AUTO_TITLE_LIMIT]


def _assistant_msg(content, calls):
    return {"role": "assistant", "content": content or "",
            "tool_calls": calls}


def _parse_args(raw):
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def _fix_bare_quotes(s):
    """把 JSON 字符串值内部「未转义的英文双引号」补成 \\" 。

    模型写对白时经常嵌套英文双引号：
        "dialogue": "收购商："少一筐，价砍一半。"／老周："少你个头！""
    这是非法 JSON（json.loads 报 Expecting ',' delimiter），会让**整块结构化数据解析失败**，
    导致剧本卡 logline 退化成整篇回答、分场/人物全空（2026-09-17 真实事故）。

    判定规则：字符串内遇到 `"` 时向后跳过空白，若下一个非空白字符不是
    `,` `:` `}` `]` 或结尾，就认定它是正文里的裸引号，补转义。
    """
    if not s or '"' not in s:
        return s
    out = []
    n = len(s)
    i = 0
    in_str = False
    while i < n:
        ch = s[i]
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == '\\':
            out.append(s[i:i + 2])
            i += 2
            continue
        if ch == '"':
            j = i + 1
            while j < n and s[j] in ' \t\r\n':
                j += 1
            nxt = s[j] if j < n else ''
            if nxt in (',', ':', '}', ']', ''):
                in_str = False
                out.append(ch)
            else:
                out.append('\\"')
            i += 1
            continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _loads_lenient(s):
    """先严格解析；失败则修「字符串内裸双引号」再解析；仍失败返回 None。"""
    try:
        return json.loads(s)
    except Exception:
        pass
    try:
        return json.loads(_fix_bare_quotes(s))
    except Exception:
        return None


def _repair_json(s):
    """修复因 max_tokens 截断导致的未闭合 JSON：补齐字符串引号、关闭未闭合对象/数组。

    只处理最常见的尾部截断场景（字符串未关、对象/数组未关），不保证修复所有非法 JSON。
    """
    s = s.strip()
    if not s:
        return s
    in_str = False
    escaped = False
    stack = []
    for ch in s:
        if in_str:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch in '{[':
                stack.append(ch)
            elif ch == '}':
                if stack and stack[-1] == '{':
                    stack.pop()
            elif ch == ']':
                if stack and stack[-1] == '[':
                    stack.pop()
    # 末尾若在字符串里，补一个引号
    if in_str:
        s += '"'
    # 去掉尾部逗号，避免补完结构后成 trailing comma
    s = s.rstrip()
    if s.endswith(','):
        s = s[:-1]
    # 关闭未闭合的对象/数组（从最近一个开始关）
    while stack:
        top = stack.pop()
        s += '}' if top == '{' else ']'
    return s


def _extract_json(text):
    """从模型输出里抽取 JSON 对象/数组。

    容错：
    - ```json 代码块（ fence 可在任意位置、前后可有废话）
    - 截断/未闭合 JSON：先做 _repair_json 修复
    - 纯 JSON 或最大 {}/[] 块提取
    """
    if not text:
        return None
    s = text.strip()

    # 去掉首尾 markdown fence；若 fence 在中间，会在下一步按 { 或 [ 切片
    if s.startswith("```"):
        s = s.strip("`").strip()
        if s.lower().startswith("json"):
            s = s[4:].strip()

    # 尝试直接解析
    v = _loads_lenient(s)
    if v is not None:
        return v

    # 【契约优先】结构化数据约定放在 ```json 代码块里 —— 精确抽取围栏块再解析。
    # 比「从第一个 { 到最后一个 }」稳得多：正文里出现 { 或尾部还有废话都不会波及。
    for fm in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text):
        block = (fm.group(1) or "").strip()
        if not block or not block.startswith(("{", "[")):
            continue
        vv = _loads_lenient(block)
        if vv is None:
            vv = _loads_lenient(_repair_json(block))
        if vv is not None:
            return vv

    # 找第一个 { 或 [ 作为 JSON 起点
    start_obj = s.find("{")
    start_arr = s.find("[")
    if start_obj == -1 and start_arr == -1:
        return None
    if start_obj != -1 and (start_arr == -1 or start_obj < start_arr):
        candidate = s[start_obj:]
    else:
        candidate = s[start_arr:]

    # 去掉末尾可能的 markdown fence 或无关文本（保留到末尾的 JSON 主体）
    candidate = re.sub(r'\n?```\s*$', '', candidate).strip()

    # 尝试解析候选区
    v = _loads_lenient(candidate)
    if v is not None:
        return v

    # 尝试修复截断
    v = _loads_lenient(_repair_json(candidate))
    if v is not None:
        return v

    # 最后兜底：找最大的 {...} 或 [...] 块并修复
    if start_obj != -1 and (start_arr == -1 or start_obj < start_arr):
        m = re.search(r"\{[\s\S]*\}", candidate)
    else:
        m = re.search(r"\[[\s\S]*\]", candidate)
    if m:
        return _loads_lenient(_repair_json(m.group(0)))
    return None


def _current_model():
    try:
        from creative.llm import ark_model
        return ark_model()
    except Exception:
        return ""
