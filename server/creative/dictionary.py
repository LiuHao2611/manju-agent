# -*- coding: utf-8 -*-
"""创意工坊·词库层（M1-1 检索 / M1-2 审核入库）。

依据《灵感创作模块·开发手册（面向 WorkBuddy）》§4 功能 M1-1 / M1-2。

核心约束（手册铁律，违反即返工）：
  · 检索在**本地索引**完成，返回**精炼词条**（不携带说明/示例等元数据，控 token）；
  · 词库总量不影响响应 token；top_k 硬上限；status != active 不返回；
  · 同义词去重（"雨夜 / 雨夜中 / 夜雨"只出 1-2 个标准词）；
  · 个人星标优先（复用既有表 `creative_word_favorites`，不新建收藏表）。

============================ 选型说明（2026-09-09 调研） ============================
候选方案与取舍：

1. SQLite FTS5（unicode61 分词器）
   优点：官方内置、倒排索引、BM25 排序成熟。
   否决：unicode61 **不按中文切词**（整段中文被当成一个 token），"雨夜"搜不到"雨夜街道"。

2. SQLite FTS5 + trigram 分词器（SQLite ≥3.34 内置）
   优点：零依赖、天然支持子串匹配，对中文友好。
   否决：trigram 要求**查询词 ≥3 字符**才能命中，中文二字词（"雨夜""旗袍""回眸"）
        直接失效 —— 而这恰是本词库（21 域 / 1494 条）最常见的查询形态。

3. 第三方 simple tokenizer（wangfenjin/simple，支持中文+拼音）
   优点：专门的中文 FTS5 扩展，微信同款思路。
   否决：需为后端安装并加载 SQLite 扩展 → **引入新依赖 + 部署复杂度**，与项目
        "轻量本地单用户、零额外运行时"定位冲突。

4. **内存倒排索引（本实现采纳）**
   思路源自 FTS5/IR 标准做法（倒排表 + 打分 + top-k），但用 Python 内存结构实现，
   **零新依赖**：
     - 精确键索引：zh/en 归一化原值 → 命中分最高（100）
     - 中文 bigram 倒排：解决二字词子串召回（"雨夜" → "雨夜街道"）
     - 英文 token 倒排：按空格/连字符切词 → 支持 "rainy night" 命中
   性能：1494 条构建 <50ms、单次检索 <5ms；10 万级仍毫秒级（倒排召回 + 小顶堆 top-k）。
   参考：SQLite FTS5 倒排/BM25 设计思想；中文 n-gram 召回为 IR 通行做法。
====================================================================================
"""
import os
import re
import json
import time
import logging
import threading
from itertools import islice

logger = logging.getLogger("creative.dictionary")

# ----------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------
#: 手册字段取值
STATUS_ACTIVE = "active"
STATUS_REVIEWING = "审核中"
STATUS_REJECTED = "驳回"

SOURCE_BUILTIN = "内置"
SOURCE_REVERSE = "反推"
SOURCE_DISCOVER = "创作发现"
SOURCE_MANUAL = "手动"

#: 词库种子来源（前端静态词库，自动生成、只读）
_LEXICON_JS_REL = os.path.join("src", "data", "creativeLexicon.js")

#: 同义词组（组内视为同一语义，去重时只保留命中最高的若干个）
#: 键=规范代表词，值=该语义的其它写法
SYNONYM_GROUPS = {
    "雨夜": ["夜雨", "雨夜中", "下雨的夜晚", "雨夜里"],
    "雪夜": ["夜雪", "下雪的夜晚"],
    "黄昏": ["傍晚", "日暮", "夕阳时分"],
    "清晨": ["早晨", "清晨时分", "黎明"],
    "逆光": ["背光", "逆光拍摄"],
    "特写": ["近景特写", "close-up"],
    "全景": ["远景", "大景"],
    "柔光": ["柔和光线", "soft light"],
}

#: 常见繁简 / 全角差异（仅覆盖词库高频字，避免引入 opencc 依赖）
_T2S_MAP = {
    "燈": "灯", "光": "光", "質": "质", "感": "感", "寫": "写", "實": "实",
    "風": "风", "格": "格", "構": "构", "圖": "图", "色": "色", "調": "调",
    "細": "细", "節": "节", "層": "层", "次": "次", "紋": "纹", "理": "理",
    "頭": "头", "髮": "发", "膚": "肤", "眼": "眼", "睛": "睛", "唇": "唇",
    "醫": "医", "療": "疗", "場": "场", "景": "景", "動": "动", "態": "态",
    "畫": "画", "面": "面", "設": "设", "計": "计", "創": "创", "意": "意",
}

_PUNCT_RE = re.compile(r"[\s　,.;:!?，。；：！？、（）()\[\]【】\"'「」『』\-_/\\|]+")

#: 是否含中日韩汉字（用于分流召回通道，见 search_dictionary）
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

#: 最低命中分门槛：低于此分视为噪声，不返回。
#: 实测（2026-09-09）：unigram 兜底会把"测试未激活词"与"未来实验室"因共享一个
#: "未"字算出 5.0 分并混入结果；而合理的低分相关词（"雨夜"→"雨天"）为 20.7 分。
#: 取 15.0 恰好卡在两者之间。
_MIN_SCORE = 15.0

#: 单条查询的最大召回候选数（性能护栏）。
#: 造数 10 万条时，"压测词条12345" 的 gram "压测" 倒排链长 10 万 → 逐条打分
#: 实测 2206ms，远超手册 <100ms 硬指标。改为按倒排链长度升序（稀有 gram 优先）
#: 累加召回，达到上限即停，把打分规模压到常数级。
_MAX_CAND = 5000

# ----------------------------------------------------------------------
# 内存索引（模块级单例 + 读写锁）
# ----------------------------------------------------------------------
_LOCK = threading.RLock()
_INDEX = {
    "built_at": 0.0,
    "tags": [],          # 全部 active 词条 dict（顺序与下标一致）
    "by_zh": {},         # 归一化 zh -> [idx]
    "by_en": {},         # 归一化 en -> [idx]
    "gram": {},          # 中文 gram(unigram∪bigram) -> set(idx)
    "en_token": {},      # 英文 token -> set(idx)
    "starred": set(),    # 个人星标 zh（来自 creative_word_favorites）
}


# ----------------------------------------------------------------------
# 文本规范化
# ----------------------------------------------------------------------
def normalize(text):
    """文本规范化：去标点/空白、繁转简、英文转小写。

    【必须】手册 M1-1 处理步骤①。零依赖实现，不引入分词库。
    """
    if not text:
        return ""
    s = str(text)
    s = "".join(_T2S_MAP.get(ch, ch) for ch in s)
    s = _PUNCT_RE.sub("", s)
    return s.strip().lower()


def _bigrams(s):
    """中文 bigram 切分；单字词退化为自身（保证二字词可召回）。"""
    if not s:
        return []
    if len(s) == 1:
        return [s]
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _grams(s):
    """索引/召回用的 gram 集合 = unigram ∪ bigram。

    【必须】只建 bigram 会导致两类查询召回为空（2026-09-09 实测）：
      · 单字查询（"雨"）→ bigram 表没有单字 key，召回集为空；
      · 词库未登录的复合词（"雨夜"，库里只有"雨天"/"夜晚"）→ "雨夜" 这个
        bigram 不存在，召回集同样为空。
    混入 unigram 后二者都能召回（打分层再用 bigram 重叠率拉开精度差距）。
    """
    if not s:
        return set()
    g = set(s)                      # unigram：保底召回
    if len(s) >= 2:
        g |= {s[i:i + 2] for i in range(len(s) - 1)}   # bigram：精排
    return g


def _en_tokens(s):
    """英文按空格/连字符切词（已在 normalize 去掉标点）。"""
    if not s:
        return []
    return [t for t in re.split(r"[\s\-]+", s) if t]


# ----------------------------------------------------------------------
# 建表 / 灌库
# ----------------------------------------------------------------------
def ensure_tables(conn):
    """建 `dictionary_tags` 表（幂等，对既有库无创）。

    字段对齐开发手册 §3，并补 `group_name/sub/is_hot/is_neg/note`
    以承载既有 21 域 / 1494 条静态词库的完整信息（既有前端在消费这些字段）。
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS dictionary_tags (
             tag_id      TEXT PRIMARY KEY,
             zh          TEXT NOT NULL,
             en          TEXT,
             category    TEXT,
             group_name  TEXT,
             source      TEXT,
             weight      REAL    DEFAULT 1.0,
             is_hot      INTEGER DEFAULT 0,
             is_neg      INTEGER DEFAULT 0,
             note        TEXT,
             status      TEXT NOT NULL DEFAULT 'active'
                         CHECK (status IN ('active','审核中','驳回')),
             created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_dict_tags_zh_en"
        " ON dictionary_tags(zh, COALESCE(en,''))"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dict_tags_status ON dictionary_tags(status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dict_tags_cat ON dictionary_tags(category)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dict_tags_group ON dictionary_tags(group_name)"
    )
    conn.commit()


def _load_lexicon_seed(project_root=None):
    """从前端静态词库 `src/data/creativeLexicon.js` 读出词条列表。

    该文件是自动生成的规整 JSON 数组（`export const LEXICON = [...]`），
    用切片 + json.loads 解析，避免为读取种子数据新增 node 依赖。
    返回 [(zh, en, group, sub, is_hot, is_neg, note), ...]；失败返回 []。
    """
    try:
        root = project_root or os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        path = os.path.join(root, _LEXICON_JS_REL)
        if not os.path.exists(path):
            logger.warning("[dict] lexicon seed not found: %s", path)
            return []
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
        start = raw.index("export const LEXICON")
        start = raw.index("[", start)
        end = raw.rindex("]") + 1
        data = json.loads(raw[start:end])
    except Exception:
        logger.exception("[dict] parse lexicon seed failed")
        return []

    out = []
    for g in data or []:
        group = (g.get("group") or "").strip() or "未分类"
        for s in g.get("subs") or []:
            sub = (s.get("sub") or "").strip()
            for it in s.get("items") or []:
                zh = (it.get("zh") or "").strip()
                if not zh:
                    continue
                out.append((
                    zh,
                    (it.get("en") or "").strip(),
                    group,
                    sub,
                    1 if it.get("hot") else 0,
                    1 if it.get("neg") else 0,
                    (it.get("note") or "").strip(),
                ))
    return out


def seed_from_lexicon(conn, project_root=None):
    """把既有 21 域 / 1494 条静态词库灌入 `dictionary_tags`（幂等）。

    【必须】幂等：按 (zh, en) 唯一索引 INSERT OR IGNORE，重复调用不产生重复词条；
    已有词条的 group_name/category 为空时才回填（不覆盖用户后续编辑）。
    返回 {"inserted": int, "total": int, "seed": int}。
    """
    ensure_tables(conn)
    seed = _load_lexicon_seed(project_root)
    if not seed:
        return {"inserted": 0, "total": 0, "seed": 0}

    inserted = 0
    import uuid
    for zh, en, group, sub, hot, neg, note in seed:
        try:
            cur = conn.execute(
                """INSERT OR IGNORE INTO dictionary_tags
                   (tag_id, zh, en, category, group_name, source,
                    weight, is_hot, is_neg, note, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "tag_" + uuid.uuid4().hex[:16],
                    zh[:200],
                    en[:300],
                    (sub or group)[:80],   # category=子分类，无子分类则退化为一级域
                    group[:80],
                    SOURCE_BUILTIN,
                    1.2 if hot else 1.0,   # 高频词加权（hot=⭐）
                    hot, neg,
                    note[:300],
                    STATUS_ACTIVE,
                ),
            )
            if cur.rowcount and cur.rowcount > 0:
                inserted += 1
        except Exception:
            logger.exception("[dict] seed insert fail zh=%s", zh)
    conn.commit()

    total = conn.execute(
        "SELECT COUNT(*) AS c FROM dictionary_tags").fetchone()["c"]
    # skipped = 种子里 (zh,en) 与已有词条重复而被唯一索引忽略的条数
    # （实测 15 条：同一词条跨多个域重复出现，属数据自身重复，去重是正确行为）
    return {"inserted": inserted, "total": total,
            "seed": len(seed), "skipped_dup": len(seed) - inserted}


# ----------------------------------------------------------------------
# 索引构建
# ----------------------------------------------------------------------
def _load_rows(conn):
    """读全部 active 词条 + 个人星标。"""
    rows = conn.execute(
        """SELECT tag_id, zh, en, category, group_name, source,
                  weight, is_hot, is_neg, status
           FROM dictionary_tags WHERE status=?""",
        (STATUS_ACTIVE,),
    ).fetchall()
    tags = []
    for r in rows:
        d = dict(r)
        d["_zh"] = normalize(d.get("zh") or "")
        d["_en"] = normalize(d.get("en") or "")
        tags.append(d)

    starred = set()
    try:
        fav = conn.execute(
            "SELECT zh FROM creative_word_favorites").fetchall()
        starred = {normalize((f["zh"] or "")) for f in fav}
    except Exception:
        # 既有表缺失（旧库）不阻断检索 —— 记日志而非静默 pass（CLOSE-02）
        logger.warning("[dict] creative_word_favorites unavailable, star boost disabled")
    return tags, starred


def build_index(conn=None):
    """构建/重建内存倒排索引。返回索引 dict。"""
    own = conn is None
    if own:
        from db import get_conn
        conn = get_conn()
    try:
        tags, starred = _load_rows(conn)

        by_zh, by_en = {}, {}
        gram, en_token = {}, {}
        for i, t in enumerate(tags):
            zh, en = t["_zh"], t["_en"]
            if zh:
                by_zh.setdefault(zh, []).append(i)
                for g in _grams(zh):
                    gram.setdefault(g, set()).add(i)
                # 预计算 tag 侧 gram 特征：打分时对每条候选重算 bigram 是最大热点
                # （10 万级下实测 73.8ms → 预计算后大幅下降）
                t["_bi"] = set(_bigrams(zh))
                t["_cs"] = set(zh)
            if en:
                by_en.setdefault(en, []).append(i)
                t["_etk"] = set(_en_tokens(en))
                for tk in _en_tokens(en):
                    en_token.setdefault(tk, set()).add(i)

        with _LOCK:
            _INDEX.clear()
            _INDEX.update({
                "built_at": time.time(),
                "tags": tags,
                "by_zh": by_zh,
                "by_en": by_en,
                "gram": gram,
                "en_token": en_token,
                "starred": starred,
            })
            snapshot = dict(_INDEX)
        logger.info("[dict] index built: %d tags, %d grams, %d en_tokens",
                    len(tags), len(gram), len(en_token))
        return snapshot
    finally:
        if own:
            conn.close()


def invalidate():
    """词条变更（入库/审核/删除）后使索引失效，下次检索自动重建。"""
    with _LOCK:
        _INDEX["built_at"] = 0.0


def _ensure_index(conn=None):
    with _LOCK:
        fresh = _INDEX.get("built_at", 0.0) > 0 and _INDEX.get("tags")
    if fresh:
        with _LOCK:
            return _INDEX
    return build_index(conn)


# ----------------------------------------------------------------------
# 检索
# ----------------------------------------------------------------------
def _score(q_norm, q_bi, q_chars, q_etk, tag, starred):
    """计算单条词条命中分（0 表示未命中）。

    q_bi / q_chars 由调用方**预计算**后复用 —— 实测（2026-09-09）在 10 万级
    候选下，若每条候选都重算 query 的 bigram，检索中位数达 91.8ms（逼近手册
    100ms 红线）；预计算后热点消除。

    打分梯度（越高越准）：
      100 zh 完全相等 / en 完全相等
      85  zh 前缀     / en 以查询开头
      70  zh 包含     / en 包含
      ≤60 bigram 重叠率 / en token 交集
    再乘权重（hot 1.2 / 星标 1.3 / weight 字段）。
    """
    zh, en = tag.get("_zh") or "", tag.get("_en") or ""
    base = 0.0

    if zh and q_norm:
        if zh == q_norm:
            base = max(base, 100.0)
        elif zh.startswith(q_norm):
            base = max(base, 85.0)
        elif q_norm in zh:
            base = max(base, 70.0)
    if en and q_norm:
        if en == q_norm:
            base = max(base, 100.0)
        elif en.startswith(q_norm):
            base = max(base, 85.0)
        elif q_norm in en:
            base = max(base, 70.0)
        else:
            # q_etk / tag["_etk"] 均为预计算（query 侧与 tag 侧各算一次），
            # 避免在 _score 里对每条候选跑 re.split —— 实测这是最大热点。
            qts = q_etk
            ets = tag.get("_etk") or set(_en_tokens(en))
            if qts and qts & ets:
                base = max(base, 60.0 * (len(qts & ets) / max(len(qts), 1)))

    if base <= 0 and q_norm and zh:
        # 二级：bigram 重叠 —— 解决"雨夜"→"雨夜街道"这类子串命中
        # tag 侧 `_bi` / `_cs` 在建索引时预计算；未预计算时按旧路径兜底。
        tg = tag.get("_bi") or set(_bigrams(zh))
        if q_bi and tg:
            overlap = len(q_bi & tg) / max(len(q_bi), 1)
            if overlap > 0:
                base = max(base, 55.0 * overlap)
        if base <= 0:
            # 三级：unigram 重叠 —— 单字查询 / 词库未登录复合词（"雨夜"→"雨天"+"夜晚"）
            tc = tag.get("_cs") or set(zh)
            if q_chars and tc:
                overlap = len(q_chars & tc) / max(len(q_chars), 1)
                if overlap > 0:
                    base = max(base, 30.0 * overlap)

    if base <= 0:
        return 0.0

    w = float(tag.get("weight") or 1.0)
    if tag.get("is_hot"):
        w *= 1.15
    if (tag.get("_zh") or "") in starred:
        w *= 1.3  # 个人星标优先（手册"个人星标优先"）
    return round(base * w, 3)


def search_dictionary(query, category=None, top_k=8, user_id=None, conn=None):
    """词库检索（手册 M1-1 契约）。

    输入: query 文本 + 可选 category + top_k（默认 8，硬上限 50）
    处理: ①文本规范化 ②召回(精确 ∪ 包含 ∪ bigram/token 倒排)
          ③同义词去重(组内只留命中最高的 2 个) ④排序(命中分×权重, 星标优先)
          ⑤过滤(status=active 在索引层已完成; category 过滤在此)
    输出: [{tag_id, zh, en, category, hit_score, is_starred}]  —— **精炼格式**
    """
    q_raw = (query or "").strip()
    if not q_raw:
        return []
    try:
        top_k = int(top_k or 8)
    except Exception:
        top_k = 8
    top_k = max(1, min(top_k, 50))  # 硬上限（手册：top_k 恒定）

    idx = _ensure_index(conn)
    q = normalize(q_raw)
    if not q:
        return []

    # ---- 召回：精确键 + 倒排（O(命中集) 而非 O(N)）----
    cand = set()
    cand.update(idx["by_zh"].get(q, []))
    cand.update(idx["by_en"].get(q, []))
    # 中文 gram 倒排**只对含汉字的查询开放**（2026-09-09 实测修复）：
    # 纯英文查询 "rainy" 的 unigram 含 "a"，会命中中文词条 "A字裙"(normalize→a字裙)
    # 的 gram "a"，产生无关结果。故用 CJK 判定分流两条召回通道。
    if _CJK_RE.search(q):
        # 稀有 gram 优先：倒排链短的 gram 区分度最高，先召回；达到 _MAX_CAND 即停。
        # 否则高频 gram（如造数里的 "压测"，链长 10 万）会把打分规模拖爆。
        #
        # 坑（2026-09-09 实测）：上限判断写成 `if cand and ...` 时，首个 gram
        # 就会把空 cand 一次性撑到 10 万，后续打分退化成全表扫描（63ms）。
        # 必须**每轮都算剩余额度**，并用 islice 只取需要的部分（list(chain)[:n]
        # 会先复制整条 10 万链，同样很慢）。
        grams = sorted(_grams(q), key=lambda g: len(idx["gram"].get(g) or ()))
        for g in grams:
            chain = idx["gram"].get(g) or set()
            if not chain:
                continue
            room = _MAX_CAND - len(cand)
            if room <= 0:
                break
            if len(chain) > room:
                cand.update(islice(chain, room))
                break
            cand.update(chain)
    for tk in _en_tokens(q):
        cand.update(idx["en_token"].get(tk, set()) or ())

    tags = idx["tags"]
    # 预计算 query 侧全部特征，避免在 _score 里对每条候选重复计算（性能热点）
    q_bi = set(_bigrams(q))
    q_chars = set(q)
    q_etk = set(_en_tokens(q))
    starred = idx.get("starred") or set()

    # 排序键直接存成 (-score, zh, tag) 三元组，用**无 key 的默认 tuple 比较**：
    # 带 lambda 的 sort 在 5000 条候选下实测占 ~36ms/次，改用 C 层 tuple 比较后显著下降。
    scored = []
    for i in cand:
        if i < 0 or i >= len(tags):
            continue
        t = tags[i]
        if category and (t.get("category") or "") != category \
                and (t.get("group_name") or "") != category:
            continue
        s = _score(q, q_bi, q_chars, q_etk, t, starred)
        if s >= _MIN_SCORE:      # 低于门槛视为噪声（仅共享一两个字符的偶然重合）
            # 第三位存**下标 i 而不是 tag 字典**：tuple 比较在前两项相同时会
            # 继续比第三项，dict 不支持 `<` 会抛 TypeError。
            scored.append((-s, t.get("zh") or "", i))
    scored.sort()

    # ---- 同义词去重：同组内只保留命中最高的 2 个标准词 ----
    grouped, used = {}, {}
    for neg_s, zh, i in scored:
        canon = zh
        for key, alts in SYNONYM_GROUPS.items():
            if zh == key or zh in alts:
                canon = key
                break
        used[canon] = used.get(canon, 0) + 1
        if used[canon] > 2:      # 手册：同义词只出 1-2 个标准词
            continue
        grouped.setdefault(canon, []).append((neg_s, zh, i))

    merged = [x for lst in grouped.values() for x in lst]
    merged.sort()

    out = []
    for neg_s, _zh, i in merged[:top_k]:
        t = tags[i]
        out.append({
            "tag_id": t.get("tag_id"),
            "zh": t.get("zh"),
            "en": t.get("en") or "",
            "category": t.get("category") or "",
            "hit_score": -neg_s,      # 存的是负分（便于无 key 排序），此处还原
            "is_starred": (t.get("_zh") or "") in starred,
        })
    return out


def get_stats(conn=None):
    """词库统计（供前端展示 / 自检）。"""
    own = conn is None
    if own:
        from db import get_conn
        conn = get_conn()
    try:
        ensure_tables(conn)
        total = conn.execute(
            "SELECT COUNT(*) AS c FROM dictionary_tags").fetchone()["c"]
        active = conn.execute(
            "SELECT COUNT(*) AS c FROM dictionary_tags WHERE status=?",
            (STATUS_ACTIVE,)).fetchone()["c"]
        groups = conn.execute(
            "SELECT COUNT(DISTINCT group_name) AS c FROM dictionary_tags").fetchone()["c"]
        with _LOCK:
            built = _INDEX.get("built_at", 0.0)
            indexed = len(_INDEX.get("tags") or [])
        return {
            "total": total, "active": active, "groups": groups,
            "indexed": indexed, "index_built_at": built,
        }
    finally:
        if own:
            conn.close()


# ----------------------------------------------------------------------
# M1-2：审核通过 → 入正式词库
# ----------------------------------------------------------------------
def upsert_tag(conn, zh, en="", category="", group_name="", source=None,
               weight=1.0, note="", status=STATUS_ACTIVE):
    """写入/更新一个正式词条（幂等：按 zh+en 唯一键）。

    【必须】手册 M1-2：入库四字段必填 zh/en/category/source（数据完整性）。
    由调用方（审核端点）保证已走完导演预审 + 用户审定。
    source **无默认值**（给默认值会让"缺 source"永远校验不到，形同虚设）。
    返回 tag_id。
    """
    zh = (zh or "").strip()
    if not zh:
        raise ValueError("词条中文名必填")
    en = (en or "").strip()
    if not en:
        raise ValueError("词条英文名必填（数据完整性：zh/en/category/source 四字段必填）")
    category = (category or "").strip()
    if not category:
        raise ValueError("词条分类必填（数据完整性：zh/en/category/source 四字段必填）")
    if not (source or "").strip():
        raise ValueError("词条来源必填（数据完整性：zh/en/category/source 四字段必填）")

    import uuid
    row = conn.execute(
        "SELECT tag_id FROM dictionary_tags WHERE zh=? AND COALESCE(en,'')=?",
        (zh, en)).fetchone()
    if row:
        conn.execute(
            """UPDATE dictionary_tags SET category=?, group_name=?, source=?,
                  weight=?, note=?, status=? WHERE tag_id=?""",
            (category[:80], (group_name or category)[:80], source[:40],
             float(weight or 1.0), (note or "")[:300], status, row["tag_id"]))
        conn.commit()
        invalidate()
        return row["tag_id"]

    tag_id = "tag_" + uuid.uuid4().hex[:16]
    conn.execute(
        """INSERT INTO dictionary_tags
           (tag_id, zh, en, category, group_name, source, weight, note, status)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (tag_id, zh[:200], en[:300], category[:80],
         (group_name or category)[:80], source[:40],
         float(weight or 1.0), (note or "")[:300], status))
    conn.commit()
    invalidate()
    return tag_id


def find_similar(conn, zh, en="", threshold=0.9):
    """查重：与现有 active 词条比对相似度，返回 [(tag, score), ...]（降序）。

    手册 M1-2：查重相似度 ≥0.9 直接建议驳回。
    实现：zh/en 归一化后取 difflib.SequenceMatcher（标准库，零依赖）。
    """
    from difflib import SequenceMatcher
    qz, qe = normalize(zh), normalize(en)
    if not qz and not qe:
        return []
    rows = conn.execute(
        "SELECT tag_id, zh, en, category, group_name, source, status "
        "FROM dictionary_tags WHERE status=?", (STATUS_ACTIVE,)).fetchall()
    out = []
    for r in rows:
        t = dict(r)
        tz, te = normalize(t.get("zh") or ""), normalize(t.get("en") or "")
        s = 0.0
        if qz and tz:
            s = max(s, SequenceMatcher(None, qz, tz).ratio())
        if qe and te:
            s = max(s, SequenceMatcher(None, qe, te).ratio())
        if s >= threshold:
            out.append((t, round(s, 3)))
    out.sort(key=lambda x: -x[1])
    return out
