# -*- coding: utf-8 -*-
"""多引擎提示词翻译模块（2026-09-21 新增）

背景：旧 /translate 仅走 MyMemory 免费网络 API（限速 / 500 字符截断 / 质量差），
用户反馈「翻译功能不太好用」。本模块按 REDUN-01 建立引擎降级链：

  1. ollama    本地 LLM（SD 提示词感知 system prompt：保留逗号 tag 结构与 (w:1.2) 权重语法）
  2. argos     Argos Translate 离线 NMT（若用户已 pip 安装 + 下载 en<->zh 模型则自动启用，
               思路落地自 github.com/argosopentech/argos-translate；未安装则诚实跳过，不强制依赖）
  3. dict      内置 Danbooru 高频词库逐 tag 直查（数据源 = 前端 src/modules/shared/components/promptLexicon.js
               单一来源，思路落地自 github.com/zhongpei/stable-diffusion-tags-translate 的 tag 词典 + 缓存方案；
               进程内 + settings 表双层缓存）
  4. mymemory  MyMemory 免费网络兜底（原有链路，保留）

约束：
- CLOSE-05 所有外部调用显式超时；
- CLOSE-02 不静默吞异常：每个引擎的失败原因记录进 errors 返回给前端展示；
- 翻译是辅助功能：全链失败时返回原文 + engine='none' + errors，绝不抛 4xx；
- 不碰业务主链路（translate_to_sd_prompt 等生产翻译不经过本模块）。
"""
import hashlib
import json
import logging
import re
import time

logger = logging.getLogger("prompt_translator")

# 进程内缓存：key = sha1(target|text) → {translated, engine}
_MEM_CACHE = {}
_MEM_CACHE_CAP = 500

# ---------- 词库（单一来源：前端 promptLexicon.js，避免两处维护） ----------

_LEX_PARSER = re.compile(r"\{\s*en:\s*'([^']+)'\s*,\s*zh:\s*'([^']+)'", re.I)
_LEXICON = None  # [(en_lower, en, zh)] 懒加载


def _lexicon_path():
    import os
    # server/features/prompt_translator.py → 项目根/src/modules/shared/components/promptLexicon.js
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "src", "modules", "shared", "components", "promptLexicon.js")


def _load_lexicon():
    global _LEXICON
    if _LEXICON is not None:
        return _LEXICON
    items = []
    try:
        with open(_lexicon_path(), "r", encoding="utf-8") as f:
            src = f.read()
        for m in _LEX_PARSER.finditer(src):
            en, zh = m.group(1).strip(), m.group(2).strip()
            if en and zh:
                items.append((en.lower(), en, zh))
    except Exception as e:
        logger.warning("[PROMPT-TR] 词库加载失败（dict 引擎降级不可用）: %s", e)
    _LEXICON = items
    return _LEXICON


# ---------- 缓存（settings 表持久化 + 进程内一层） ----------

def _cache_key(target, text):
    # v2：v1 期间存在 dict 引擎 en→en bug 的污染缓存，升版本弃用
    return "prompttr:v2:" + hashlib.sha1((target + "|" + text).encode("utf-8")).hexdigest()[:24]


def _cache_get(key):
    if key in _MEM_CACHE:
        return dict(_MEM_CACHE[key], cached=True)
    try:
        from db import get_conn
        conn = get_conn()
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        conn.close()
        if row and row["value"]:
            obj = json.loads(row["value"])
            if obj and obj.get("translated"):
                _MEM_CACHE[key] = obj
                return dict(obj, cached=True)
    except Exception:
        pass
    return None


def _cache_put(key, obj):
    if len(_MEM_CACHE) >= _MEM_CACHE_CAP:
        _MEM_CACHE.pop(next(iter(_MEM_CACHE)))
    _MEM_CACHE[key] = obj
    try:
        from db import get_conn
        conn = get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?,?,strftime('%s','now'))",
            (key, json.dumps(obj, ensure_ascii=False)))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("[PROMPT-TR] 缓存写入失败（不影响翻译结果）: %s", e)


# ---------- 引擎 1：本地 Ollama LLM（SD 提示词感知） ----------

_SYS_ZH2EN = (
    "You are a Stable Diffusion prompt translator. Translate the user's Chinese prompt into "
    "English SD prompt tags. Rules: keep the comma-separated tag structure and order; keep "
    "weight syntax like (xxx:1.2) and brackets unchanged; use common Danbooru-style English "
    "tags; output ONLY the translated prompt, no explanations, no quotes, no extra text."
)
_SYS_EN2ZH = (
    "你是 Stable Diffusion 提示词翻译引擎。把用户的英文提示词翻译成简体中文。规则：保留逗号分隔的 "
    "tag 结构与顺序；保留 (xxx:1.2) 等权重语法与括号原样；每个 tag 给出简短准确的中文释义；"
    "只输出翻译结果，不要任何解释、引号或多余文字。"
)

_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def _tr_ollama(text, target):
    """本地 Ollama 翻译。模型未启动 / 超时 / 返回空 → 抛异常由降级链接管。"""
    from ai_local import _get_ollama_url, _http_post_json, _get_llm_model_config, MODEL
    # 模型取 settings「创作」项本地配置；在线 provider 时退回默认本地模型
    try:
        cfg = _get_llm_model_config("create")
        model = (cfg.get("model") if cfg.get("provider") != "online" else None) or MODEL
    except Exception:
        model = MODEL
    sys_prompt = _SYS_ZH2EN if target == "en" else _SYS_EN2ZH
    payload = json.dumps({
        "model": model,
        "prompt": sys_prompt + "\n\n用户提示词：\n" + text,
        "stream": False,
        "keep_alive": 0,  # 与全项目约定一致：翻译完即卸载，给 ComfyUI 让显存
        "options": {"temperature": 0.1},
    }).encode("utf-8")
    url = _get_ollama_url().rstrip("/") + "/api/generate"
    body = _http_post_json(url, payload, timeout=120, max_retries=1)
    out = (json.loads(body).get("response") or "").strip()
    out = _THINK_RE.sub("", out).strip()          # qwen3 思考模型剥离 <think>
    out = out.strip().strip('"').strip("'").strip()
    if not out:
        raise RuntimeError("Ollama 返回为空")
    return out


# ---------- 引擎 2：Argos Translate（可选离线 NMT，装了才启用） ----------

def _tr_argos(text, target):
    try:
        from argostranslate import translate as agt
        from argostranslate import package as agp
    except Exception:
        raise RuntimeError("Argos Translate 未安装（pip install argostranslate 后下载 en<->zh 模型即可启用）")
    src, dst = ("zh", "en") if target == "en" else ("en", "zh")
    installed = [(p.from_code, p.to_code) for p in agp.get_installed_packages()]
    if (src, dst) not in installed:
        raise RuntimeError("Argos 无 %s->%s 模型（argospm install translate-%s_%s）" % (src, dst, src, dst))
    out = agt.translate(text, src, dst).strip()
    if not out:
        raise RuntimeError("Argos 返回为空")
    return out


# ---------- 引擎 3：内置词库逐 tag 直查（离线、零延迟） ----------

def _tr_dict(text, target):
    lex = _load_lexicon()
    if not lex:
        raise RuntimeError("内置词库为空")
    tags = [t.strip() for t in text.split(",")]
    translated, hit = [], 0
    if target == "zh":
        m = {}  # en_lower → zh（显式构建，勿用 dict(lex)：三元组会错取 en→en）
        for en_l, en, zh in lex:
            m.setdefault(en_l, zh)
        for t in tags:
            # 提取 tag 核心词：剥掉前后权重括号与 :1.2 权重（(glow:1.2) → glow）
            core = re.sub(r"^[\(\[\s]+", "", t.lower())
            core = re.sub(r"[\)\]\s]+$", "", core)
            core = re.sub(r":\d+(?:\.\d+)?\s*$", "", core).strip()
            z = m.get(core)
            if z and core:
                # 原位替换核心词，完整保留权重语法：(glow:1.2) → (辉光:1.2)
                translated.append(re.sub(re.escape(core), z, t, count=1, flags=re.I))
                hit += 1
            else:
                translated.append(t)
    else:
        m = {}  # zh → en 反查
        for en_l, en, zh in lex:
            m.setdefault(zh, en)
        for t in tags:
            e = m.get(t.strip())
            if e:
                translated.append(e)
                hit += 1
            else:
                translated.append(t)
    if not hit:
        raise RuntimeError("词库无命中")
    out = ", ".join(translated)
    if hit < len([t for t in tags if t]) * 0.5:
        # 命中率过低时结果半中半英价值有限 → 交由下一引擎（诚实标记）
        raise RuntimeError("词库命中率过低（%d/%d）" % (hit, len(tags)))
    return out


# ---------- 引擎 4：MyMemory 网络兜底（原有链路复用） ----------

def _tr_mymemory(text, target):
    from features.reference_set import _net_translate, _translate_en
    if len(text) > 480:
        # MyMemory 单次 500 字符硬限制：按标点切段逐段翻
        parts, cur = [], ""
        for piece in re.split(r"([,，。.；;\n])", text):
            if len(cur) + len(piece) > 450:
                if cur:
                    parts.append(cur)
                cur = piece
            else:
                cur += piece
        if cur:
            parts.append(cur)
        out_parts = []
        for pp in parts:
            try:
                if target == "zh":
                    out_parts.append(_net_translate(pp, timeout=8, langpair="en|zh") or pp)
                else:
                    out_parts.append(_translate_en(pp) or pp)
            except Exception:
                out_parts.append(pp)
        return "".join(out_parts)
    if target == "zh":
        return _net_translate(text, timeout=8, langpair="en|zh") or text
    return _translate_en(text)


_ENGINES = [
    ("ollama", _tr_ollama),
    ("argos", _tr_argos),
    ("dict", _tr_dict),
    ("mymemory", _tr_mymemory),
]


def translate_prompt(text, target="zh"):
    """多引擎降级翻译入口。返回 {translated, engine, took_ms, cached, errors}。

    全链失败：translated=原文、engine='none'、errors=各引擎失败原因（前端如实展示）。
    """
    t0 = time.time()
    key = _cache_key(target, text)
    hit = _cache_get(key)
    if hit:
        hit["took_ms"] = int((time.time() - t0) * 1000)
        return hit
    errors = []
    for name, fn in _ENGINES:
        try:
            out = fn(text, target)
            if out and out.strip() and out.strip() != text.strip():
                obj = {"translated": out.strip(), "engine": name,
                       "took_ms": int((time.time() - t0) * 1000), "cached": False}
                _cache_put(key, {k: obj[k] for k in ("translated", "engine")})
                logger.info("[PROMPT-TR] engine=%s target=%s len=%d took=%dms",
                            name, target, len(text), obj["took_ms"])
                return obj
            errors.append("%s: 返回空或与原文相同" % name)
        except Exception as e:
            errors.append("%s: %s" % (name, e))
            logger.warning("[PROMPT-TR] 引擎 %s 失败: %s", name, e)
    return {"translated": text, "engine": "none",
            "took_ms": int((time.time() - t0) * 1000), "cached": False, "errors": errors}
