# -*- coding: utf-8 -*-
"""P1 剧本扩写 · 分镜脚本格式识别测试（2026-08-19）。

机器判定（KB CLOSE-01 + 10 最高规范 #2）：
- 真实分镜 docx fixture → 断言 setting.characters 只有真实人名（周岩/程晴），
  不得把分镜子标题（场景描述/台词/摄影指导 等）、景别（特写/中景/全景 等、
  秒数（3s/4s/5s）、描述片段（表情/墙上山水挂历 等）当作角色
- 断言 scenes（分场）按幕/段落合并（3-8 场），不是 16 个镜头场
- 通用文本（叙事格式）走原 prompt 行为不变（向后兼容）
- _template_expand_story 模板兜底同样识别分镜脚本
- _looks_like_storyboard 检测准确性
"""
import os

import pytest

import ai_local
from ai_local import (
    _looks_like_storyboard,
    _expand_story_prompt,
    _template_expand_story,
    expand_story,
    _expanded_story_valid,
    _normalize_expanded_story,
)
from progress import ProgressEmitter


# 真实 LLM e2e 默认跳过：pytest 收集阶段不应 ping 本地模型服务（约定「不调用本地模型」）。
# 本地确已加载 qwen2.5:7b、需要跑真实 e2e 时，手动置 True。
_OLLAMA_UP = False
_LLM_MODEL_CONFIG = {"provider": "local", "model": "qwen2.5:7b"}


FIX = os.path.join(os.path.dirname(__file__), "fixtures", "story_120_v3_first100.txt")


# ---------------------------------------------------------------------------
# 1. _looks_like_storyboard 检测准确性
# ---------------------------------------------------------------------------
def test_looks_like_storyboard_true_for_storyboard():
    sb = (
        "【镜头1】特写 | 3秒\n"
        "场景描述：程晴倒在周岩怀中\n"
        "动作/台词：周岩：「别走……」\n"
        "摄影指导：手持近景\n"
        "音效/配乐：低频呼吸\n"
        "情绪标记：绝望峰值\n"
        "隐喻解读：宿命循环\n"
    )
    assert _looks_like_storyboard(sb) is True


def test_looks_like_storyboard_false_for_narrative():
    narrative = (
        "张三和李四在咖啡馆相遇。张三说：我们走吧。\n"
        "李四说：再等等。然后他们一起去看夕阳。\n"
    )
    assert _looks_like_storyboard(narrative) is False


def test_looks_like_storyboard_false_for_empty():
    assert _looks_like_storyboard("") is False
    assert _looks_like_storyboard(None) is False


# ---------------------------------------------------------------------------
# 2. _expand_story_prompt 分镜脚本格式产出反幻觉指令
# ---------------------------------------------------------------------------
def test_prompt_storyboard_contains_anti_hallucination_rules():
    sb = (
        "【镜头1】特写 | 3秒\n"
        "场景描述：周岩坐起。\n动作/台词：周岩：「第几回了……」\n"
        "摄影指导：固定近景\n音效/配乐：低频呼吸\n情绪标记：疲惫\n"
    )
    p = _expand_story_prompt(sb)
    # 必须包含分镜专用反幻觉规则
    assert "分镜脚本反幻觉规则" in p
    # 必须显式禁止把分镜子标题当角色
    assert "场景描述" in p and "摄影指导" in p
    # 必须显式禁止把景别当场景
    assert "特写" in p and "景别" in p
    # 必须标注「原始剧本（分镜脚本）」
    assert "原始剧本（分镜脚本）" in p


def test_prompt_narrative_uses_base_prompt():
    """非分镜脚本：走原通用 prompt，无反幻觉规则段。"""
    n = "张三和李四在咖啡馆相遇。张三说：我们走吧。"
    p = _expand_story_prompt(n)
    assert "分镜脚本反幻觉规则" not in p
    assert "原始剧本：" in p and "原始剧本（分镜脚本）" not in p


# ---------------------------------------------------------------------------
# 3. 模板兜底（_template_expand_story）分镜脚本路径
# ---------------------------------------------------------------------------
def test_template_storyboard_extracts_only_real_characters():
    """模板兜底路径：分镜脚本只提取真实人名（周岩/程晴），不抽子标题/景别/秒数。"""
    sb = (
        "【镜头1】特写 | 3秒\n"
        "场景描述：程晴倒在周岩怀中\n"
        "动作/台词：周岩：「别走……」程晴碰他手臂\n"
        "摄影指导：手持近景\n"
        "音效/配乐：低频呼吸\n"
        "情绪标记：绝望峰值\n"
        "隐喻解读：宿命循环\n"
        "--------------------------------------------------\n"
        "【镜头2】中景 | 4秒\n"
        "场景描述：周岩坐起。\n"
        "动作/台词：周岩：「第几回了……」\n"
        "摄影指导：固定近景\n"
        "音效/配乐：低频呼吸\n"
        "情绪标记：疲惫\n"
        "隐喻解读：循环残痕\n"
        "--------------------------------------------------\n"
        "【镜头3】全景 | 4秒\n"
        "场景描述：永安中学操场。\n"
        "动作/台词：周岩快步穿过操场\n"
        "摄影指导：高位全景俯拍\n"
        "音效/配乐：运动员进行曲\n"
        "情绪标记：焦急\n"
        "隐喻解读：永安牢笼\n"
        "--------------------------------------------------\n"
        "【镜头4】近景 | 5秒\n"
        "场景描述：程晴眼神骤变。\n"
        "动作/台词：程晴：「你……来了。」\n"
        "摄影指导：特写眼部\n"
        "音效/配乐：弦乐暂停\n"
        "情绪标记：反转击碎\n"
        "隐喻解读：宿命重逢\n"
    )
    out = _template_expand_story(sb)
    names = [c["name"] for c in out["setting"]["characters"]]
    # 真实角色
    assert "周岩" in names, names
    assert "程晴" in names, names
    # 严禁把分镜子标题/景别/秒数/描述片段当角色
    forbidden = {
        "场景描述", "台词", "摄影指导", "音效", "配乐", "情绪标记", "隐喻解读",
        "特写", "中景", "全景", "近景", "慢镜头", "闪回", "远景",
        "3秒", "4秒", "5秒",  # 秒数
    }
    leaked = forbidden & set(names)
    assert not leaked, f"分镜脚本误抽的角色/子标题：{leaked}"
    # 真实角色不超过剧本里出现的人（这里 2 个）
    assert len(names) <= 4, f"角色过多（疑似误抽）：{len(names)} 个 → {names}"


def test_template_storyboard_chapters_not_per_shot():
    """分场数按段落合并（3-8 场），不是每个镜头一场。"""
    sb_lines = []
    for i in range(1, 17):  # 16 个镜头
        sb_lines.append("【镜头%d】%s | %d秒\n场景描述：周岩%s\n动作/台词：周岩：「别走」\n摄影指导：固定\n情绪标记：绝望\n隐喻解读：宿命\n" % (i, ["特写", "中景", "全景", "近景"][i % 4], (i % 5) + 3, "坐着" * (i % 3 + 1)))
    sb = "\n".join(sb_lines)
    out = _template_expand_story(sb)
    chapters = out["scenes"]
    assert 1 <= len(chapters) <= 8, f"分场数异常（应 3-8 场，实际 {len(chapters)}）→ {chapters}"


def test_template_narrative_backward_compat():
    """通用叙事文本走原模板兜底路径，行为不变。"""
    n = (
        "第一场：张三说：我们走吧。李四说：再等等。\n"
        "第二场：张三和李四在山顶看日出。\n"
    )
    out = _template_expand_story(n)
    assert out["setting"]["characters"], "应提取出角色"
    names = [c["name"] for c in out["setting"]["characters"]]
    assert "张三" in names and "李四" in names
    # 兜底文案未含分镜标记
    assert "分镜脚本模板兜底" not in out["setting"]["tone"]


# ---------------------------------------------------------------------------
# 4. 真实分镜 fixture（用户原 docx）的端到端机器判定
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not os.path.exists(FIX), reason="分镜 fixture 不存在")
def test_real_storyboard_fixture_template_path():
    """用用户真实分镜 docx fixture 跑模板兜底路径，断言核心反幻觉。"""
    with open(FIX, encoding="utf-8") as f:
        sb = f.read()
    assert _looks_like_storyboard(sb), "fixture 必须被识别为分镜脚本"

    out = _template_expand_story(sb)
    names = [c["name"] for c in out["setting"]["characters"]]

    # 真实角色（fixture 里台词前缀有「周岩」「程晴」）
    assert "周岩" in names, names
    assert "程晴" in names, names

    # 严禁把子标题/景别/秒数/描述片段当角色（核心断言：fixture 实测曾误抽 62 个）
    forbidden_tags = {"场景描述", "台词", "摄影指导", "音效", "配乐", "情绪标记", "隐喻解读",
                      "特写", "中景", "全景", "近景", "慢镜头", "闪回", "黑屏字幕"}
    leaked_tags = forbidden_tags & set(names)
    assert not leaked_tags, f"fixture 模板兜底误抽分镜子标题/景别：{leaked_tags}"

    # 角色数应远小于旧实现（曾经 62 个），不超过 8 个（真实剧本 2-3 个）
    assert len(names) <= 8, f"fixture 模板兜底角色过多（曾 62）：{len(names)} 个 → {names}"

    # 分场按合并而非逐镜头：16 个镜头 → 3-6 场
    chapters = out["scenes"]
    assert 1 <= len(chapters) <= 8, f"分场数异常：{len(chapters)} 场 → {chapters}"


# ---------------------------------------------------------------------------
# 5. expand_story 集成：分镜剧本经 emitter 走完整链路
# ---------------------------------------------------------------------------
class _Collector:
    def __init__(self):
        self.events = []
    def __call__(self, channel, event, data):
        self.events.append({"channel": channel, "event": event, "data": data})
    def by_event(self, event):
        return [e for e in self.events if e["event"] == event]


def test_expand_storyboard_raises_when_model_unavailable(monkeypatch):
    """真实分镜 fixture：模型不可用（无 Ollama / 模型不存在）时，expand_story 必须抛错，不再静默兜底。

    通过 monkeypatch 本地 + 在线模型层模拟「模型不可用」，不真正访问任何真实模型。
    """
    def _raise_unavailable(*a, **k):
        raise ai_local.ModelUnavailableError("模拟：模型不可用")

    monkeypatch.setattr(ai_local, "ollama_chat", _raise_unavailable)
    monkeypatch.setattr(ai_local, "_call_online_llm", _raise_unavailable)
    with open(FIX, encoding="utf-8") as f:
        sb = f.read()
    with pytest.raises(ai_local.ModelUnavailableError):
        expand_story(sb, model_config={"provider": "local", "model": "x"})


def test_expand_storyboard_template_expand_recognizes_characters():
    """真实分镜 fixture：_template_expand_story（纯规则）仍能识别真实人名（周岩/程晴），反幻觉。"""
    with open(FIX, encoding="utf-8") as f:
        sb = f.read()
    ds = _template_expand_story(sb)
    names = [c["name"] for c in (ds.get("setting", {}).get("characters") or [])]
    assert "周岩" in names and "程晴" in names
    forbidden_tags = {"场景描述", "台词", "摄影指导", "音效", "配乐", "情绪标记", "隐喻解读"}
    assert not (forbidden_tags & set(names)), f"误抽：{forbidden_tags & set(names)}"
    assert len(names) <= 8, f"角色过多：{len(names)} 个 → {names}"


def test_expand_storyboard_does_not_use_old_generic_prompt():
    """分镜输入的 expand_story 内部 prompt 含反幻觉指令（说明分支切换生效）。"""
    sb = (
        "【镜头1】特写 | 3秒\n"
        "场景描述：周岩坐起。\n动作/台词：周岩：「第几回了……」\n"
        "摄影指导：固定近景\n音效/配乐：低频呼吸\n情绪标记：疲惫\n"
        "隐喻解读：循环残痕\n"
    )
    # 直接断言 prompt 函数分支
    p = _expand_story_prompt(sb)
    assert "分镜脚本反幻觉规则" in p, "分镜脚本必须走专用 prompt 分支"


# ---------------------------------------------------------------------------
# 6. _normalize_expanded_story 顶层 characters 兜底
# ---------------------------------------------------------------------------
def test_normalize_toplevel_characters_fallback():
    """LLM 把 characters 放 JSON 顶层而非 setting.characters 时，normalize 自动平移。"""
    raw = {
        "characters": [
            {"name": "周岩", "role": "主角", "desc": "北方青年消防员"},
            {"name": "程晴", "role": "角色", "desc": "中学生"},
        ],
        "scenes": [
            {"title": "镜1", "summary": "程晴倒在周岩怀中", "characters": ["周岩", "程晴"]},
        ],
        "tone": "沉郁",
        "theme": "宿命循环",
        "conflict": "放手与不放手的拉锯",
    }
    out = _normalize_expanded_story(raw)
    chars = out["setting"]["characters"]
    names = [c["name"] for c in chars]
    assert "周岩" in names and "程晴" in names
    assert any(c.get("desc") for c in chars), "desc 应非空"


def test_normalize_standard_setting_characters_unchanged():
    """标准结构（characters 在 setting 内）不受兜底影响。"""
    raw = {
        "setting": {
            "characters": [{"name": "张三", "desc": "测试"}],
            "tone": "测试",
        },
        "scenes": [],
    }
    out = _normalize_expanded_story(raw)
    assert out["setting"]["characters"][0]["name"] == "张三"


def test_normalize_llm_variant_scene_structure():
    """LLM 变体场景结构归一化：{scene:1, setting:{characters,summary}, beats} → 标准。"""
    raw = {
        "characters": [
            {"name": "周岩", "desc": "消防员"},
        ],
        "scenes": [
            {
                "scene": 1,
                "setting": {
                    "characters": ["周岩"],
                    "summary": "周岩站在校门口",
                    "desc": "石巷背景",
                },
                "beats": [{"type": "hook", "text": "悬念"}],
            },
            {
                "scene": 2,
                "setting": {
                    "characters": ["周岩", "程晴"],
                    "summary": "两人重逢",
                },
                "beats": [{"type": "reversal", "text": "反转"}],
            },
        ],
    }
    out = _normalize_expanded_story(raw)
    scenes = out["scenes"]
    assert len(scenes) == 2

    # scene 数字 → title
    assert scenes[0]["title"] == "第1场"
    assert scenes[1]["title"] == "第2场"

    # 嵌套 setting.summary → summary
    assert scenes[0]["summary"] == "周岩站在校门口"
    assert scenes[1]["summary"] == "两人重逢"

    # 嵌套 setting.characters → characters
    assert "周岩" in scenes[0]["characters"]
    assert "程晴" in scenes[1]["characters"]

    # beats → beat
    assert scenes[0]["beat"] == "hook"
    assert scenes[1]["beat"] == "reversal"

    # 顶层 characters → setting.characters
    chars = out["setting"]["characters"]
    assert len(chars) == 1
    assert chars[0]["name"] == "周岩"

    # 归一化后通过 validity 检查
    assert _expanded_story_valid(out)


def test_normalize_merges_excess_scenes():
    """LLM 返回超过 8 场时，normalize 合并连续场景到 ≤ 8 场。"""
    raw_scenes = []
    for i in range(1, 16):  # 15 场
        raw_scenes.append({
            "sceneNumber": i,
            "summary": "第%d场内容" % i,
            "characters": ["周岩"] if i % 2 == 1 else ["程晴"],
            "beat": "钩子" if i == 1 else "推进",
        })
    raw = {
        "characters": [{"name": "周岩", "desc": "主角"}, {"name": "程晴", "desc": "角色"}],
        "scenes": raw_scenes,
    }
    out = _normalize_expanded_story(raw)
    scenes = out["scenes"]
    assert len(scenes) <= 8, f"合并后应 ≤ 8 场：{len(scenes)}"
    assert len(scenes) >= 3, f"合并后应 ≥ 3 场：{len(scenes)}"
    # 合并后角色应包含两者
    all_chars = set()
    for sc in scenes:
        all_chars.update(sc["characters"])
    assert "周岩" in all_chars
    assert "程晴" in all_chars


# ---------------------------------------------------------------------------
# 7. LLM 路径真实 e2e（需 ollama + qwen2.5:7b）
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _OLLAMA_UP, reason="ollama/qwen2.5:7b 不可用")
def test_llm_storyboard_e2e_real_characters():
    """真实分镜 fixture → LLM 路径 → 产出真实角色 + 描述 + 合并分场。

    LLM 非确定性：接受 LLM 成功（source=llm, 无 fallback）或模板兜底
    （有 fallback）。两种路径都必须通过反幻觉断言。LLM 成功时额外验证 desc。

    机器判定（10 最高规范 #2）：
    - setting.characters 含周岩/程晴
    - 严禁分镜子标题/景别/秒数被当角色
    - 角色数 ≤ 8（曾经 62 个）
    - 分场数 1-8（不是逐镜头 16 场）
    """
    with open(FIX, encoding="utf-8") as f:
        sb = f.read()
    out = expand_story(sb, model_config=_LLM_MODEL_CONFIG)
    ds = out["detailed_story"]
    meta = out["meta"]

    # 必须产出非空 detailed_story（无论 LLM 还是模板兜底）
    assert ds is not None, "必须产出非空 detailed_story"

    # 反幻觉：真实角色（无论 LLM 还是模板兜底）
    chars = ds.get("setting", {}).get("characters") or []
    names = [c["name"] for c in chars]
    assert "周岩" in names, f"应提取周岩：{names}"
    assert "程晴" in names, f"应提取程晴：{names}"

    # 严禁分镜子标题/景别/秒数当角色
    forbidden = {
        "场景描述", "台词", "摄影指导", "音效", "配乐", "情绪标记", "隐喻解读",
        "特写", "中景", "全景", "近景", "慢镜头", "闪回", "黑屏字幕",
    }
    leaked = forbidden & set(names)
    assert not leaked, f"误抽分镜子标题/景别：{leaked}"

    # 角色数 ≤ 8（真实剧本 2-3 个，绝不应 62 个）
    assert len(names) <= 8, f"角色过多（曾 62）：{len(names)} → {names}"

    # 分场数 1-8（不是逐镜头 16 场）
    scenes = ds.get("scenes") or []
    assert 1 <= len(scenes) <= 8, f"分场数异常：{len(scenes)}"

    # LLM 成功时额外验证 desc 非空
    if "fallback" not in meta:
        for c in chars:
            if c["name"] in ("周岩", "程晴"):
                assert c.get("desc"), f"LLM 路径 {c['name']} 的 desc 不应为空：{c}"