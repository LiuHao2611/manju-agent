# -*- coding: utf-8 -*-
"""导演 Agent 全局监督 · 风险规则引擎（设计文档 §6）。

机制（§6 表末行）：
    操作 → operation_logs（由调用方记录）→ 本引擎评估「风险规则表」
         → 有风险 → 推 director.review（悬浮球弹「导演审查：…」）
         → 无风险 → 静默（仅调用方记 operation_logs，不推前台，不打扰）

覆盖五阶段监督点（§6 表）：
    P1  扩写剧情一致性 / 提取完整性 / 参考图校验
    P2  分镜完整性 / 匹配置信度
    P3  提交前检查（胶囊缺失 / 意图缺失）
    P4  生成失败 / 品控不过
    P5  合成缺音频 / 时长异常

设计原则（与 contracts.py 一致）：纯函数、零副作用、可机器验证；
publish_review_if_risk 仅在命中风险时推前台，且 WS 不可用自动 no-op 不阻断主流程。
"""
from typing import Dict, Any, List, Optional

import realtime  # 复用 publish_director_review；WS 不可用自动 no-op（见 realtime.publish）


class ReviewIssue:
    """单条导演审查风险。"""

    def __init__(self, stage: str, code: str, level: str, message: str, suggestion: Optional[str] = None):
        self.stage = stage
        self.code = code
        self.level = level            # "warning" | "error"
        self.message = message
        self.suggestion = suggestion

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "code": self.code,
            "level": self.level,
            "message": self.message,
            "suggestion": self.suggestion,
        }


# ----------------------------------------------------------------------
# 各阶段风险规则（纯函数；输入 payload dict，返回 List[ReviewIssue]）
# 每条规则独立、可单测；新增监督点只需在此追加函数并注册到 _RULES。
# ----------------------------------------------------------------------

def _p1_rules(p: Dict[str, Any]) -> List[ReviewIssue]:
    issues: List[ReviewIssue] = []
    if p.get("story_deviated"):
        issues.append(ReviewIssue(
            "P1", "p1_deviate", "warning", "扩写偏离原文设定",
            "请核对 P1 扩写后的设定总表是否与原意一致"))
    missing = p.get("missing_assets") or []
    if missing:
        issues.append(ReviewIssue(
            "P1", "p1_extract_missing", "warning",
            "角色/场景未提取：%s" % "、".join(missing),
            "请在 P1 资产页补齐缺失资产的提取"))
    low = p.get("low_clarity_refs") or []
    if low:
        issues.append(ReviewIssue(
            "P1", "p1_ref_low_clarity", "warning",
            "参考图清晰度偏低：%s" % "、".join(low),
            "建议重生成标准肖像/参考图（导演逐个校验）"))
    return issues


def _p2_rules(p: Dict[str, Any]) -> List[ReviewIssue]:
    issues: List[ReviewIssue] = []
    missing_action = p.get("missing_action_shots") or []
    if missing_action:
        issues.append(ReviewIssue(
            "P2", "p2_missing_action", "warning",
            "分镜缺动作：%s" % "、".join(str(x) for x in missing_action),
            "请为这些分镜补充动作扩写（P2·意图与控制）"))
    unmatched = p.get("unmatched_mentions") or []
    if unmatched:
        issues.append(ReviewIssue(
            "P2", "p2_unmatched", "warning",
            "提及但无匹配资产：%s" % "、".join(unmatched),
            "建议在 P1 提取「%s」或在分镜中用 @胶囊 绑定" % "、".join(unmatched)))
    return issues


def _p3_rules(p: Dict[str, Any]) -> List[ReviewIssue]:
    issues: List[ReviewIssue] = []
    unbound = p.get("unbound_shots") or []
    if unbound:
        issues.append(ReviewIssue(
            "P3", "p3_unbound", "warning",
            "分镜未绑定角色：%s，进入 P4 前建议补绑" % "、".join(str(x) for x in unbound),
            "请在这些分镜中拖入 @角色胶囊 再提交生成"))
    missing_intent = p.get("missing_intent_shots") or []
    if missing_intent:
        issues.append(ReviewIssue(
            "P3", "p3_missing_intent", "warning",
            "分镜缺意图（运镜/动作）：%s" % "、".join(str(x) for x in missing_intent),
            "请补全运镜与动作（P2 已产出，可在 P3 微调）"))
    return issues


def _p4_rules(p: Dict[str, Any]) -> List[ReviewIssue]:
    issues: List[ReviewIssue] = []
    if p.get("failed"):
        issues.append(ReviewIssue(
            "P4", "p4_generate_failed", "error",
            "视频生成失败：%s" % (p.get("reason") or "未知原因"),
            "查看失败原因后在推理监控页重试或跳过该分镜"))
    elif p.get("qc_passed") is False:
        retry = int(p.get("retry_count") or 0)
        if retry >= 2:
            issues.append(ReviewIssue(
                "P4", "p4_qc_fail", "error",
                "品控未通过（静态视频已重试 %d 次）" % retry,
                "建议更换运镜/首帧锚定策略或跳过"))
        else:
            issues.append(ReviewIssue(
                "P4", "p4_qc_warn", "warning",
                "品控未完全通过，已自动重试", "无需操作，导演正在重试"))
    return issues


def _p5_rules(p: Dict[str, Any]) -> List[ReviewIssue]:
    issues: List[ReviewIssue] = []
    if p.get("tts_failed"):
        issues.append(ReviewIssue(
            "P5", "p5_tts_failed", "warning",
            "TTS 生成失败，已跳过音频", "可后续单独补录旁白"))
    has_audio = p.get("has_audio")
    if has_audio is False and not p.get("tts_failed"):
        issues.append(ReviewIssue(
            "P5", "p5_no_audio", "warning",
            "成片无音频轨道", "请检查旁白/背景音设置"))
    dur = p.get("duration_anomaly")
    if dur:
        issues.append(ReviewIssue(
            "P5", "p5_duration", "warning",
            "时长异常：%s" % dur, "请检查分镜拼接与转场设置"))
    return issues


_RULES = {
    "P1": _p1_rules,
    "P2": _p2_rules,
    "P3": _p3_rules,
    "P4": _p4_rules,
    "P5": _p5_rules,
}

# 阶段 → 默认操作名（供 operation_logs / 事件 operation 字段）
_DEFAULT_OPERATION = {
    "P1": "p1_review", "P2": "p2_review", "P3": "p3_submit_check",
    "P4": "segment_generate", "P5": "project_synthesize",
}


def evaluate_review(stage: str, payload: Dict[str, Any]) -> List[ReviewIssue]:
    """评估某阶段风险规则，返回命中列表（空 = 无风险，应静默）。"""
    fn = _RULES.get(stage)
    if not fn:
        return []
    return fn(payload or {})


def publish_review_if_risk(
    project_id: Any,
    stage: str,
    payload: Dict[str, Any],
    operation: str = "",
) -> List[ReviewIssue]:
    """评估并在命中风险时推 director.review（悬浮球弹提示）；无风险静默。

    返回命中的 ReviewIssue 列表，便于调用方记入 operation_logs。
    任何异常均被吞掉并降级为单条 error 风险（不阻断主流程，符合 CLOSE-02
    不静默吞异常 + CLOSE 不阻断；WS 不可用由 realtime 自动 no-op）。
    """
    try:
        issues = evaluate_review(stage, payload)
    except Exception as e:  # noqa: BLE001 — 审查引擎自身异常不得拖垮主流程
        issues = [ReviewIssue(stage, "%s_eval_err" % stage.lower(), "error",
                              "导演审查评估异常：%s" % e)]
    if issues:
        try:
            realtime.publish_director_review(project_id, {
                "operation": operation or _DEFAULT_OPERATION.get(stage, "%s_review" % stage),
                "stage": stage,
                "risk": True,
                "issues": [i.to_dict() for i in issues],
                "message": issues[0].message,
                "level": "error" if any(i.level == "error" for i in issues) else "warning",
            })
        except Exception:
            # WS 不可用：不阻断主流程
            pass
    return issues
