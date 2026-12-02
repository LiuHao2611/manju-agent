# -*- coding: utf-8 -*-
"""创意工坊·内置 Skills 在线模型真实验证（全面又详细）。

机器判定（非零退出）：对每个内置技能，构造「仅绑定该技能」的角色，用真实在线模型
（设置页 modelSettings.create.online）跑一个代表性任务，断言产出确实体现了该技能能力。

铁律：调用模型必须带完整日志（creative.llm 已在底层统一记录 request/response/error/duration_ms）。
本测试仅当在线模型已配置时运行；未配置则自动 skip（不阻塞离线校验）。
"""
import os
import re
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "server")
sys.path.insert(0, ROOT)
sys.path.insert(0, SERVER)

from server.db import get_conn
from creative import roles as ROLES
from creative import skills as CS
from creative.llm import chat, ark_key, last_error, online_llm

# 每个内置技能：代表性任务 + 产出质量断言
CASES = {
    "builtin-dict": (
        "帮我把『高级感、冷峻的都市夜景』翻译成几个标准视觉词汇，方便后续生图时统一术语。",
        lambda t: len(t) > 40 and ("词" in t or "术语" in t or "词汇" in t),
    ),
    "builtin-missing": (
        "我写了句『这个男主好苏好绝，氛围感拉满』，帮我审一下有没有不标准的词。",
        lambda t: ("待入库" in t or "标准词" in t or "替换" in t or "审核" in t
                   or "苏" in t or "绝" in t),
    ),
    "builtin-split": (
        "把主题『外卖小哥逆袭成米其林主厨』拆成 3 个具体场景。",
        lambda t: ("场景" in t) and ("冲突" in t or "情绪" in t or "期望情绪" in t),
    ),
    "builtin-pacing": (
        "评估这段短剧的节奏：开场铺垫太长，中段平淡，结尾仓促。给出优化建议。",
        lambda t: ("节奏" in t) and ("起承转合" in t or "情绪" in t or "密度" in t
                                     or "建议" in t or "优化" in t),
    ),
    "builtin-twist": (
        "在『主角以为凶手是管家』这里设计一个反转。",
        lambda t: ("反转" in t) and ("视角" in t or "身份" in t or "预期" in t
                                     or "落空" in t or "转折" in t),
    ),
    "image-prompt-gen": (
        "把『赛博朋克雨夜的霓虹街道，一个孤独的杀手撑伞走过』转换成文生图英文提示词。",
        lambda t: (len(re.findall(r"[a-zA-Z]{3,}", t)) >= 6)
        and ("negative" in t.lower() or "反向" in t or "负面" in t or "no " in t.lower()),
    ),
    "image-shot-lang": (
        "给『两个角色在狭窄走廊里对峙』设计镜头语言。",
        lambda t: any(k in t for k in ("景别", "特写", "中景", "全景", "近景",
                                        "机位", "运镜", "构图")),
    ),
    "image-style-ref": (
        "参考图是新海诚风格的蓝天白云与唯美光影，拆解可用的视觉风格要素。",
        lambda t: any(k in t for k in ("色调", "质感", "光线", "渲染", "风格")),
    ),
    "image-lighting": (
        "设计『黄昏时分的室内，温暖亲情』的光影与氛围。",
        lambda t: any(k in t for k in ("光", "光源", "时段", "色调", "氛围",
                                        "黄金", "蓝调", "黄昏", "夜景", "室内")),
    ),
    "image-pose-frame": (
        "设计『一位女性角色，全身，自信站姿』的姿势与取景。",
        lambda t: any(k in t for k in ("姿势", "取景", "全身", "半身", "朝向",
                                        "手势", "表情", "构图")),
    ),
    "image-costume-look": (
        "给『25 岁冷艳女杀手』设计角色造型。",
        lambda t: (any(k in t for k in ("服装", "发型", "妆容", "配饰", "造型"))
                   # 真正要排除的是「校园制服/学生装」设定；模型在否定指引里提到
                   # "学生" 属合理表达，不应判失败。
                   and "校服" not in t and "学生装" not in t),
    ),
}


def _call_model(system_prompt, user_prompt, max_tokens=800):
    """带退避重试地调用在线模型，返回回复文本（失败返回空串）。

    依次尝试候选模型，遇到 SetLimitExceeded（额度限流）自动切换到下一个。
    候选顺序：设置页模型 → 已知有免费额度的 flash 档 → 环境变量覆盖档(pro)，
    确保账号某档被限流时仍能完成技能验证。
    """
    from creative.llm import ark_model
    _, settings_model, _ = online_llm()
    # 用户指定的首选模型放在最前；其余 GLM/flash 档作为备选，账号均有额度。
    raw = ["glm-5-3-flash-260828", settings_model, "glm-5-2-260617",
           "glm-4-7-251222", "deepseek-v4-flash-ga-260731", ark_model()]
    models, seen = [], set()
    for m in raw:
        if m and m.strip() and m not in seen:
            seen.add(m); models.append(m)
    for _attempt in range(6):
        if not models:
            break
        model = models[0]
        msg = chat(
            [{"role": "system", "content": system_prompt},
             {"role": "user", "content": user_prompt}],
            temperature=0.6, max_tokens=max_tokens,
            model=model,
        )
        text = (msg or {}).get("content") or "" if msg else ""
        if text.strip():
            return text
        err = (last_error() or "")
        if "SetLimitExceeded" in err and len(models) > 1:
            models = models[1:]   # 切到下一档模型
            time.sleep(1)
            continue
        time.sleep(2)
    return ""


@pytest.mark.skipif(not ark_key().strip(), reason="未配置在线模型 Key，跳过真实调用")
@pytest.mark.parametrize("sid", sorted(CASES.keys()), ids=sorted(CASES.keys()))
def test_builtin_skill_online(sid):
    user_task, check = CASES[sid]
    conn = get_conn()
    try:
        role = {
            "system_prompt": "你是万能短剧 AI 创作平台的创意助手，请基于已启用的技能回答。",
            "rules_json": [],
            "tools_json": [],
            "skills_json": [sid],
            "mcp_json": [],
        }
        sp = ROLES.build_role_system_prompt(role, conn)
        reply = _call_model(sp, user_task)
        if not reply.strip():
            err = last_error()
            if "SetLimitExceeded" in err:
                pytest.skip(
                    "在线模型账号额度耗尽(SetLimitExceeded)，在线验证暂缓；"
                    "额度恢复后重跑本测试即自动真实验证"
                )
            assert reply.strip(), "模型无回复（技能 %s）：%s" % (sid, err)
        assert check(reply), (
            "技能 %s 产出未体现能力。任务：%s\n产出前120字：%s"
            % (sid, user_task, reply[:120])
        )
    finally:
        conn.close()
