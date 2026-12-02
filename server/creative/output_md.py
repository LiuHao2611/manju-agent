# -*- coding: utf-8 -*-
"""创作工作台 · 成品 Markdown 渲染（人可直读）。

把 agent._finish 的结构化产出（scope: script / plan / image）渲染成 Markdown，
供前端「📖 查看」内置侧边栏阅读与「⬇ 下载 MD」。JSON 原始结构化数据仍双写保留。

约束：纯函数、无 IO、无副作用；只读传入 dict，不修改它。
"""
import json
import logging

logger = logging.getLogger("manju.creative.output_md")


def _s(v):
    return "" if v is None else str(v).strip()


def _tag(v):
    """词条可能是 str 或 {zh,en} dict —— 统一取中文（无则英文）。"""
    if isinstance(v, dict):
        return _s(v.get("zh")) or _s(v.get("en"))
    return _s(v)


def _bullets(items):
    return "\n".join(["- %s" % _tag(x) for x in items if _tag(x)])


def _head(d, title):
    bits = []
    if d.get("round"):
        bits.append("第 %s 轮" % d.get("round"))
    if _s(d.get("model")):
        bits.append(_s(d.get("model")))
    return "# %s%s\n" % (title, (" · " + " · ".join(bits)) if bits else "")


def _logline(d):
    lg = _s(d.get("logline"))
    if not lg:
        return ""
    return "## 梗概\n\n> %s\n" % lg.replace("\n", "\n> ")


def render_output_md(data):
    """把成品 dict 渲染为 Markdown 文本（末尾含命中/缺失词与元信息）。"""
    d = data if isinstance(data, dict) else {}
    scope = _s(d.get("scope")) or "image"
    try:
        if scope == "script":
            body = _script(d)
        elif scope == "plan":
            body = _plan(d)
        else:
            body = _image(d)
        return body + _footer(d)
    except Exception as e:  # CLOSE-02：不静默吞，降级为可读兜底
        logger.warning("[output_md] render failed (fallback to raw): %s", e)
        try:
            raw = json.dumps(d, ensure_ascii=False, indent=2)
        except Exception:
            raw = _s(d)
        return "# 成品（原始数据）\n\n```json\n%s\n```\n" % raw


def _script(d):
    out = [_head(d, "剧本"), _logline(d)]
    beats = d.get("beats") or []
    if beats:
        out.append("## 起承转合\n")
        for b in beats:
            if not isinstance(b, dict):
                continue
            out.append("### %s\n\n%s\n" % (_s(b.get("name")) or "—", _s(b.get("content"))))
    scenes = d.get("scenes") or []
    if scenes:
        out.append("## 分场（%d）\n" % len(scenes))
        for s in scenes:
            if not isinstance(s, dict):
                continue
            meta = [x for x in (_s(s.get("location")), _s(s.get("time"))) if x]
            chars = [_s(c) for c in (s.get("characters") or []) if _s(c)]
            if chars:
                meta.append("、".join(chars))
            no = _s(s.get("no"))
            out.append("### 场 %s%s\n" % (no, (" · " + " · ".join(meta)) if meta else ""))
            if _s(s.get("action")):
                out.append("%s\n" % _s(s.get("action")))
            if _s(s.get("dialogue")):
                out.append("> %s\n" % _s(s.get("dialogue")).replace("\n", "\n> "))
    chars2 = d.get("characters") or []
    if chars2:
        out.append("## 人物（%d）\n" % len(chars2))
        for c in chars2:
            if not isinstance(c, dict):
                continue
            out.append("### %s\n" % (_s(c.get("name")) or "—"))
            if _s(c.get("motivation")):
                out.append("- 动机：%s" % _s(c.get("motivation")))
            if _s(c.get("trait")):
                out.append("- 特质：%s" % _s(c.get("trait")))
            out.append("")
    return "\n".join([x for x in out if x != None]) + "\n"


def _plan(d):
    out = [_head(d, "分镜"), _logline(d)]
    shots = d.get("shots") or []
    if shots:
        out.append("## 分镜（%d）\n" % len(shots))
        for s in shots:
            if not isinstance(s, dict):
                continue
            meta = [x for x in (_s(s.get("shot_type")), _s(s.get("camera")), _s(s.get("angle"))) if x]
            no = _s(s.get("no"))
            out.append("### 镜 %s%s\n" % (no, (" · " + " · ".join(meta)) if meta else ""))
            if _s(s.get("action")):
                out.append("%s\n" % _s(s.get("action")))
            if _s(s.get("dialogue")):
                out.append("> %s\n" % _s(s.get("dialogue")).replace("\n", "\n> "))
    return "\n".join([x for x in out if x != None]) + "\n"


def _image(d):
    out = [_head(d, "画面提示词")]
    groups = d.get("groups") or []
    answer = _s(d.get("answer"))
    # 降级路径：模型未按约定输出 ``` 提示词组时，agent 把整段回答同时塞进 prompt_zh。
    # 若按「单组提示词」渲染会把它标成「**中文**：<散文>」，对读者是误导 → 改标「原文回答」。
    degraded = bool(
        (not groups) and answer
        and _s(d.get("prompt_zh")) == answer
        and not _s(d.get("prompt_en"))
    )
    if degraded:
        out.append("## 原文回答\n\n%s\n" % answer)
        return "\n".join([x for x in out if x != None]) + "\n"
    if not groups:
        # 旧 JSON 形态（prompt_en / prompt_zh 单组）向后兼容
        if _s(d.get("prompt_en")) or _s(d.get("prompt_zh")):
            groups = [{"title": "", "en": d.get("prompt_en"), "zh": d.get("prompt_zh"),
                       "negative": d.get("negative")}]
    emitted = 0
    if groups:
        for i, g in enumerate(groups):
            if not isinstance(g, dict):
                continue
            title = _s(g.get("title")) or "组 %d" % (i + 1)
            zh, neg, en = _s(g.get("zh")), _s(g.get("negative")), _s(g.get("en"))
            if not (zh or en):
                continue          # 全空组不产出标题，避免出现「## 组 2」下空无一物
            emitted += 1
            out.append("## %s\n" % title)
            if zh:
                out.append("**中文**：%s\n" % zh)
            if neg:
                out.append("**负面词**：%s\n" % neg)
            if en:
                out.append("```text\n%s\n```\n" % en)
    if not emitted and answer:
        # 兜底：组全空但仍有回答全文 → 原样呈现，绝不产出「只有标题」的空文件
        out.append("## 原文回答\n\n%s\n" % answer)
    return "\n".join([x for x in out if x != None]) + "\n"


def _footer(d):
    out = ["\n---\n"]
    ut = d.get("used_tags") or []
    mt = d.get("missing_tags") or []
    if ut:
        out.append("- 命中词（%d）：%s" % (len(ut), "、".join([_tag(x) for x in ut if _tag(x)])))
    if mt:
        out.append("- 缺失词（%d）：%s" % (len(mt), "、".join([_tag(x) for x in mt if _tag(x)])))
    meta = []
    if d.get("tool_calls") is not None:
        meta.append("工具调用 %s 次" % d.get("tool_calls"))
    if d.get("round"):
        meta.append("轮次 %s" % d.get("round"))
    if _s(d.get("model")):
        meta.append("模型 %s" % _s(d.get("model")))
    if meta:
        out.append("- 元信息：%s" % " · ".join(meta))
    out.append("")
    return "\n".join(out)
