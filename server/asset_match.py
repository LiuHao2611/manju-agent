# -*- coding: utf-8 -*-
"""
五阶段 P2·4.3 资产匹配引擎（面向 WorkBuddy 设计文档）。

四层匹配（输入→处理→输出）：
  L1 精确名称匹配：实体名 ↔ assets.name（精确 / 包含）
  L2 别名归一：高相似度（difflib 相似度≥0.8）或别名映射（短名不做编辑距离兜底，避免误匹配）
  L3 描述性指代：描述短语 ↔ 身份卡特征（outfit/body_type/hairstyle）
  L4 上下文消歧：同名候选按分镜上下文（dialogue/场景/role_type）推断

降级路径：四层皆不中 → 保留原文 + action="skip"（绝不无脑字符串替换）。

所有函数均为纯逻辑、可单测；LLM 仅作为可选 hook（layer2/layer3/layer4 的 llm_fn），
缺省走确定性规则，保证单测可断言、离线可跑。
"""
import re
import difflib
from dataclasses import dataclass, field, asdict
from typing import Optional


# 角色定位归一：文档「主角/配角/NPC」，库内枚举 protagonist/supporting/antagonist
ROLE_CN_TO_ENUM = {"主角": "protagonist", "配角": "supporting", "反派": "antagonist", "npc": "npc"}
ROLE_ENUM_TO_CN = {"protagonist": "主角", "supporting": "配角", "antagonist": "反派"}

_STOPWORDS = {"的", "了", "一个", "这个", "那个", "穿", "戴", "拿", "举", "在", "和", "与", "着"}


def normalize_name(s):
    """归一化实体名：去空白、去常见包裹符号、转小写（中文保留）。"""
    if not s:
        return ""
    s = str(s).strip()
    s = re.sub(r"[\s@\[\]{}<>\"]+", "", s)
    return s.lower()


def _asset_name_key(a):
    return normalize_name(a.get("name") or "")


def layer1_exact(entity, assets):
    """第 1 层 · 精确名称匹配（覆盖 ~60%）。

    输入：实体名 + 资产库 assets.name
    处理：① 精确相等；② 实体名作为子串出现在某资产名，或资产名作为子串出现在实体名
    输出：命中 → (asset, confidence=1.0)；未中 → None
    """
    e = normalize_name(entity)
    if not e or not assets:
        return None
    # 精确相等（双向）
    for a in assets:
        if _asset_name_key(a) == e:
            return a
    # 包含匹配（name in text / text in name），取最长匹配避免「王」误中「王妈」
    best = None
    for a in assets:
        k = _asset_name_key(a)
        if not k:
            continue
        if (e in k or k in e) and len(k) >= 1:
            if best is None or len(k) > len(_asset_name_key(best)):
                best = a
    return best


def layer2_alias(entity, assets, alias_map=None, llm_fn=None):
    """第 2 层 · 别名归一（覆盖 ~20%）。

    输入：实体名（如「小周」）+ 角色清单 + 可选 alias_map（{昵称: 真名}）+ 可选 llm_fn
    处理：① alias_map 直接命中；② 编辑距离 ≤2（difflib ratio ≥0.8）；③ 可调用 llm_fn 多选一
    输出：命中 → asset；未中 → None（进入第 3 层）
    """
    e = normalize_name(entity)
    if not e or not assets:
        return None
    alias_map = alias_map or {}
    # ① 显式别名映射
    if e in alias_map:
        target = normalize_name(alias_map[e])
        for a in assets:
            if _asset_name_key(a) == target:
                return a
    # ② 高相似度匹配：difflib 相似度 ≥0.8；或编辑距离 ≤2 且至少共享一个字。
    #    短名（2 字）中文任意组合的编辑距离恒≤2，必须加「共享字」约束，
    #    否则会把不相关资产误归一（如「程晴」↔「教室」）。共享字约束保留了
    #    近重名匹配（如「周严」↔「周岩」共享「周」）。
    for a in assets:
        k = _asset_name_key(a)
        if not k:
            continue
        if difflib.SequenceMatcher(None, e, k).ratio() >= 0.8:
            return a
        if _edit_distance(e, k) <= 2 and any(ch in k for ch in e):
            return a
    # ③ LLM 多选一（可选）
    if llm_fn:
        try:
            name = llm_fn(entity, [a.get("name") for a in assets])
            if name:
                for a in assets:
                    if _asset_name_key(a) == normalize_name(name):
                        return a
        except Exception:
            pass
    return None


def _bigrams(s):
    """中文 2-gram 集合（去标点空白），用于中日文子串级重叠匹配。"""
    s = re.sub(r"[\s，。、！？；：,.\"']+", "", s or "")
    return set(s[i:i + 2] for i in range(len(s) - 1))


def _bigram_overlap(a, b):
    return len(_bigrams(a) & _bigrams(b))


def layer3_semantic(entity, assets, llm_fn=None):
    """第 3 层 · 描述性指代（覆盖 ~10%）。

    输入：描述短语（如「穿蓝白校服的男生」）+ 身份卡（outfit/body_type/hairstyle）
    处理：① 特征 2-gram 重叠（outfit/body_type 含描述片段，如「蓝白校服」⊂「蓝白校服」）；
          ② 可调用 llm_fn 语义匹配
    输出：明确 → asset；模糊 → None（action 交由调用方置 "suggest"）
    """
    e = (entity or "").strip()
    if not e or not assets:
        return None
    scored = []
    for a in assets:
        feats = " ".join([
            a.get("outfit") or "", a.get("body_type") or "", a.get("hairstyle") or "",
            a.get("description") or "",
        ])
        ov = _bigram_overlap(e, feats)
        if ov >= 2:
            scored.append((ov, a))
    if scored:
        scored.sort(key=lambda x: -x[0])
        return scored[0][1]
    if llm_fn:
        try:
            name = llm_fn(entity, assets)
            if name:
                for a in assets:
                    if _asset_name_key(a) == normalize_name(name):
                        return a
        except Exception:
            pass
    return None


def layer4_context(entity, candidates, context=None, llm_fn=None):
    """第 4 层 · 上下文消歧（覆盖 ~10%）。

    输入：同名候选列表 + 分镜上下文（dialogue/场景文本）+ role_type
    处理：① 上下文 2-gram 重叠命中候选 description（如「数学」⊂「数学老师」）；
          ② role_type 定位词命中上下文加权；③ 可调用 llm_fn 推断
    输出：最可能 asset；无法确定 → None（action 交由调用方置 "suggest"）
    """
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    ctx = (context or "").strip()
    if ctx:
        scored = []
        for a in candidates:
            blob = " ".join([a.get("description") or "", a.get("role_type") or "", a.get("outfit") or ""])
            score = _bigram_overlap(ctx, blob)
            if a.get("role_type"):
                # role_type 定位词命中上下文（如「主角」⊂「主角牺牲」）
                cn = ROLE_ENUM_TO_CN.get(a["role_type"], "")
                if cn and cn in ctx:
                    score += 3
            scored.append((score, a))
        scored.sort(key=lambda x: -x[0])
        if scored[0][0] > 0:
            return scored[0][1]
    if llm_fn:
        try:
            name = llm_fn(entity, candidates, context)
            if name:
                for a in candidates:
                    if _asset_name_key(a) == normalize_name(name):
                        return a
        except Exception:
            pass
    return None


def _edit_distance(a, b):
    """Levenshtein 编辑距离。"""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[lb]


@dataclass
class MatchResult:
    entity: str
    matched: bool
    asset_id: Optional[str] = None
    asset_name: Optional[str] = None
    asset_type: Optional[str] = None  # character | role | prop | scene（供前端重建 shot.refs 对象）
    match_level: Optional[str] = None  # exact_name | alias | semantic | context
    confidence: float = 0.0
    action: str = "skip"  # bind | suggest | skip
    candidates: list = field(default_factory=list)  # 同名消歧候选 asset_id 列表
    reason: str = ""

    def to_dict(self):
        d = asdict(self)
        return d


def match_entity(entity, assets, context=None, alias_map=None, llm_fn=None):
    """四层匹配编排（输入→处理→输出）。

    处理：L1 → L2 → L3 → L4，首层命中即停；
          L1/L2 命中 → action="bind"；
          L3/L4 产出候选但需确认 → action="suggest"（悬浮球询问，不硬替换）；
          四层皆空 → action="skip"（保留原文）。
    输出：MatchResult
    """
    e = (entity or "").strip()
    if not e:
        return MatchResult(entity=e, matched=False, action="skip", reason="空实体")

    # L1 精确
    a1 = layer1_exact(e, assets)
    if a1:
        return MatchResult(
            entity=e, matched=True, asset_id=a1.get("asset_id"),
            asset_name=a1.get("name"), asset_type=a1.get("type"),
            match_level="exact_name",
            confidence=1.0, action="bind", reason="精确名称匹配",
        )

    # L2 别名
    a2 = layer2_alias(e, assets, alias_map=alias_map, llm_fn=llm_fn)
    if a2:
        return MatchResult(
            entity=e, matched=True, asset_id=a2.get("asset_id"),
            asset_name=a2.get("name"), asset_type=a2.get("type"),
            match_level="alias",
            confidence=0.9, action="bind", reason="别名归一匹配",
        )

    # L3 描述性指代
    a3 = layer3_semantic(e, assets, llm_fn=llm_fn)
    if a3:
        return MatchResult(
            entity=e, matched=True, asset_id=a3.get("asset_id"),
            asset_name=a3.get("name"), asset_type=a3.get("type"),
            match_level="semantic",
            confidence=0.7, action="suggest",
            reason="描述性指代命中身份卡，建议确认",
        )

    # L4 上下文消歧（先收集同名/同特征候选）
    # 候选：与实体名高度相似（difflib 相似度≥0.6，杜绝短名编辑距离误匹配）或 description 含实体名的资产
    cands = [a for a in assets if _asset_name_key(a) and (difflib.SequenceMatcher(None, e, _asset_name_key(a)).ratio() >= 0.6)]
    if not cands:
        cands = [a for a in assets if e in (a.get("description") or "")]
    a4 = layer4_context(e, cands, context=context, llm_fn=llm_fn)
    if a4:
        return MatchResult(
            entity=e, matched=True, asset_id=a4.get("asset_id"),
            asset_name=a4.get("name"), asset_type=a4.get("type"),
            match_level="context",
            confidence=0.6, action="suggest",
            candidates=[c.get("asset_id") for c in cands],
            reason="上下文消歧命中，建议确认",
        )

    return MatchResult(entity=e, matched=False, action="skip",
                       candidates=[c.get("asset_id") for c in cands],
                       reason="四层均未匹配，保留原文")


_CAPSULE_RE = re.compile(r"@\[([^\]]+)\]")


def replace_with_capsules(text, matches):
    """第 4.4 层 · 资产胶囊替换（输入→处理→输出）。

    输入：分镜文本 + 匹配结果列表（action=bind 才替换）
    处理：按匹配结果（action=bind）把原文实体名替换为 @[资产名]；
          action=suggest 不替换（保留原文 + 由调用方标记）；action=skip 保留原文。
    输出：替换后的文本（P3 加载即显示胶囊）
    """
    if not text or not matches:
        return text
    binds = [m for m in matches if getattr(m, "action", None) == "bind" and getattr(m, "asset_name", None)]
    if not binds:
        return text
    result = text
    for m in binds:
        name = m.asset_name
        entity = getattr(m, "entity", "") or name
        # 避免重复包裹（已是 @[name] 则跳过）
        if "@[%s]" % name in result:
            continue
        # 优先替换原文实体名：别名/描述性指代命中时 entity ≠ asset_name（如「小周」→「周岩」），
        # 必须按 entity 定位，否则这类别名在分镜文本里永远无法被替换成胶囊。
        needles = [entity] if (not name or name == entity) else [entity, name]
        for needle in needles:
            if not needle:
                continue
            # 优先整词替换（前后非中文/字母数字边界）
            pattern = re.compile(r"(?<![\u4e00-\u9fa5A-Za-z0-9])%s(?<![\u4e00-\u9fa5A-Za-z0-9])" % re.escape(needle))
            # 退化为简单包含替换
            if re.search(pattern, result):
                result = pattern.sub("@[%s]" % name, result)
                break
            if needle in result:
                result = result.replace(needle, "@[%s]" % name, 1)
                break
    return result


def extract_entities_for_matching(text):
    """从分镜文本粗提候选实体（按 @胶囊 / 引号 / 常见称谓切分）。

    用于把分镜文本切成「可匹配片段」，配合 match_entity 逐片段匹配。
    返回片段列表（保留顺序，含非实体普通文本由调用方决定）。
    """
    if not text:
        return []
    # 已存在的胶囊视为已绑定，跳过
    chunks = _CAPSULE_RE.sub(lambda m: "\u0000[%s]\u0000" % m.group(1), text)
    parts = re.split(r"[\u0000]", chunks)
    out = []
    for p in parts:
        if p.startswith("[") and p.endswith("]"):
            continue  # 胶囊占位，跳过
        out.append(p)
    return out
