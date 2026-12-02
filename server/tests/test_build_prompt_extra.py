"""回归测试：ai_local.build_prompt 必须支持 objective_extra 参数（零侵入兼容）。

根因：2026-08-19 用户报「扩写剧本报错」。
诊断链路：story/expand 端点 404 → 重启后端后返 200 但 meta.error="build_prompt() got an unexpected keyword argument 'objective_extra'"
根因：_expand_story_prompt() 用了 objective_extra kwarg，但 build_prompt 签名只有 (role, objective, constraints, invariants)
修复：build_prompt 增加 objective_extra=None 兼容（拼接在 objective 末尾）。

本测试：
  1) build_prompt 不传 objective_extra → 输出与旧版一致（向后兼容，零破坏）
  2) build_prompt 传 objective_extra="原始剧本：<story>" → 内容出现在任务段落
  3) _expand_story_prompt() 不再抛 TypeError
  4) 当 Ollama 离线时，expand_story 必须抛 ModelUnavailableError（不再模板兜底）
"""
import pytest

from ai_local import build_prompt, _expand_story_prompt, expand_story
import ai_local


def test_build_prompt_without_extra_unchanged():
    """旧调用方（无 objective_extra）输出格式不变（向后兼容）。"""
    out = build_prompt(
        role="你是测试员",
        objective="做这件事",
        constraints=["约束1", "约束2"],
        invariants=["不变量1"],
    )
    # 关键结构必须保留
    assert "# 角色" in out
    assert "你是测试员" in out
    assert "# 任务" in out
    assert "做这件事" in out
    assert "# 约束" in out
    assert "- 约束1" in out
    assert "# 不可变（硬性，必须严格遵守）" in out
    assert "- 不变量1" in out
    # 未传 extra 时不应当拼接空行/分隔符
    assert "原始剧本" not in out


def test_build_prompt_with_extra_appended():
    """新增 objective_extra 必须出现在任务段（且在 constraints/invariants 前）。"""
    out = build_prompt(
        role="你是编剧",
        objective="把剧本扩写",
        objective_extra="原始剧本：\n清晨，林夏浇花。",
    )
    assert "# 任务" in out
    assert "把剧本扩写" in out
    assert "原始剧本" in out
    # 必须在任务段，不应在 # 约束/# 不可变 段被截断
    task_section_end = out.find("# 角色") if "# 角色" in out[1:] else len(out)
    # objective_extra 内容应当在 # 任务 段落内
    task_idx = out.index("# 任务")
    extra_idx = out.index("原始剧本")
    assert extra_idx > task_idx, "objective_extra 必须在 # 任务 段内"


def test_build_prompt_with_extra_empty_string_noop():
    """空字符串 objective_extra 视为「无 extra」，不污染输出。"""
    out = build_prompt(role="r", objective="o", objective_extra="")
    assert "原始剧本" not in out
    # 不应产生额外的空行段
    assert out.count("\n\n\n") == 0


def test_expand_story_prompt_does_not_raise_typeerror():
    """_expand_story_prompt() 不能再因 objective_extra kwarg 抛 TypeError。"""
    out = _expand_story_prompt("一行测试剧本内容")
    assert isinstance(out, str)
    assert "原始剧本" in out
    assert "一行测试剧本内容" in out


def test_expand_story_raises_when_model_offline(monkeypatch):
    """Ollama 离线 / 模型不存在时，expand_story 必须抛 ModelUnavailableError（不再模板兜底）。

    同时 monkeypatch ollama_chat 与 _call_online_llm 模拟「模型不可用」，不真正访问本地/在线模型
    （项目默认 modelSettings.create 为在线 doubao，单纯 patch ollama_chat 会漏掉在线分支）。
    """
    monkeypatch.setattr(ai_local, "ollama_chat", lambda *a, **k: (_ for _ in ()).throw(
        ai_local.ModelUnavailableError("模拟：模型不可用")))
    monkeypatch.setattr(ai_local, "_call_online_llm", lambda p, cfg: (None, {"error": "模拟：模型不可用"}))
    with pytest.raises(ai_local.ModelUnavailableError):
        expand_story("一行测试剧本", model_config={"provider": "local", "model": "no-such-model"}, emitter=None)
