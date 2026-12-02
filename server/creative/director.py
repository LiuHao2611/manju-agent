# -*- coding: utf-8 -*-
"""导演监督（M4-2）。

对一次创作会话做质量审查：检查提示词是否体现主体/意图、是否过短、词条是否冲突，
给出「通过 / 警告 / 建议重做」结论，并把导演点评推送进思考流（决策②摘要+全文两级）。

持续监督的轻量实现：创作完成后或用户点「导演审查」时调用一次；如需实时监督，
可在 agent 工具循环末尾按节点调用本函数（每次小幅校验）。
"""
import logging
import json

from creative import sessions as S
from creative import stream as ST

logger = logging.getLogger("creative.director")

REC_DIR = S.REC_THINK  # 导演点评归入「思考」流


def _safe_json(v, default=None):
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return default


def _add_dir_record(conn, session_id, summary, full_text, trace_id):
    rec = S.add_record(conn, session_id, REC_DIR, summary=summary[:400],
                       full_text=full_text, tool_data=None, node_id=None)
    rid = rec.get("record_id") if isinstance(rec, dict) else rec
    ST.publish_record_append(session_id, {
        "record_id": rid, "type": REC_DIR,
        "summary": summary, "full_text": full_text, "node_id": None,
    }, trace_id)
    return rid


def director_review_creation(conn, session_id, trace_id="dir"):
    """审查一次创作会话，返回 {verdict, issues, suggestion} 并推送思考流。"""
    sess = S.get_session(conn, session_id)
    if not sess:
        return {"verdict": "error", "issues": ["会话不存在"], "suggestion": ""}
    nodes = sess.get("nodes") or []
    intent = {}
    prompts = []
    used_tags = []
    missing_tags = []
    for n in nodes:
        cs = n.get("content_snapshot") or {}
        if n.get("node_type") == "意图解析":
            intent = cs.get("elements") or {}
        elif n.get("node_type") == "提示词产出":
            prompts.append(cs.get("prompt_zh") or "")
            prompts.append(cs.get("prompt_en") or "")
            used_tags += cs.get("used_tags") or []
            missing_tags += cs.get("missing_tags") or []

    full = " ".join(prompts)
    issues = []
    subj = (intent.get("subject") or "").strip()
    if subj and subj not in full:
        issues.append("提示词未体现主体「%s」" % subj)
    style = (intent.get("style") or "").strip()
    if style and style not in full:
        issues.append("提示词未体现风格「%s」" % style)
    if full and len(full) < 40:
        issues.append("提示词过短（<40字），细节与质感不足")
    used_zh = {t.get("zh") for t in used_tags if t.get("zh")}
    for m in missing_tags:
        if m.get("zh") and m.get("zh") in used_zh:
            issues.append("词条冲突：「%s」同时命中与缺失" % m.get("zh"))

    if not full:
        verdict = "建议重做"
        issues.append("尚无提示词产出，无法审查")
    elif not issues:
        verdict = "通过"
    elif len(issues) <= 2:
        verdict = "警告"
    else:
        verdict = "建议重做"

    suggestion = "" if verdict == "通过" else "建议：补强主体/风格描述，或换更贴合的词条后再出图"
    summary = "导演点评〔%s〕：%s" % (verdict, "、".join(issues) if issues else "无明显问题，可进入出图")
    _add_dir_record(conn, session_id, summary,
                   json.dumps({"verdict": verdict, "issues": issues, "suggestion": suggestion},
                              ensure_ascii=False), trace_id)
    return {"verdict": verdict, "issues": issues, "suggestion": suggestion}
