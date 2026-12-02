# -*- coding: utf-8 -*-
"""P5 合成阶段「步骤级进度不得出现假进度」机器判定测试（设计文档 §4.2 / §9 红线）。

验证点：
① build_synth_steps 仅把「实际会执行」的后期列入步骤列表；
② 关闭 TTS/BGM/字幕时，对应步骤不在列表中，ProgressEmitter 也绝不推进这些步骤（无假进度）；
③ step_by_name 对不在列表的步骤为 no-op（不前进、不报错）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from progress import ProgressEmitter
from ai_local import build_synth_steps


class _Collector:
    def __init__(self):
        self.events = []

    def __call__(self, channel, event, data):
        self.events.append((event, data))


def test_build_synth_steps_default_only_core():
    # 默认仅视频拼接：只有首尾两步，绝不列 TTS/BGM/字幕
    assert build_synth_steps({}) == ["拼接/转场后处理", "编码导出"]


def test_build_synth_steps_audio_alias_enables_tts():
    # 前端惯用 audio 标志须等价驱动 TTS 步骤
    assert "TTS 旁白" in build_synth_steps({"audio": True})
    assert "TTS 旁白" in build_synth_steps({"tts": True})


def test_build_synth_steps_subtitle_enabled():
    assert "字幕烧录" in build_synth_steps({"subtitle": True})


def test_build_synth_steps_bgm_with_path():
    assert "BGM/混流" in build_synth_steps({"bgm": True, "bgm_path": "/some/bgm.mp3"})


def test_build_synth_steps_order_and_combinations():
    steps = build_synth_steps({"tts": True, "subtitle": True,
                                "bgm": True, "bgm_path": "/x.mp3"})
    assert steps[0] == "拼接/转场后处理"
    assert steps[-1] == "编码导出"
    assert steps.index("TTS 旁白") < steps.index("BGM/混流") < steps.index("字幕烧录")


def test_emitter_no_fake_progress_when_features_off():
    # 模拟 P5 默认（仅视频拼接）：步骤列表只有 2 步
    steps = build_synth_steps({"audio": False, "subtitle": False})
    assert "TTS 旁白" not in steps and "字幕烧录" not in steps
    c = _Collector()
    em = ProgressEmitter("t1", trace_id="abc", steps=steps, model="ffmpeg", publish_fn=c)
    em.start()
    # 尝试推进一个未列入的步骤——必须 no-op（不前进、不报错）
    em.step_by_name("TTS 旁白")
    em.step_by_name("字幕烧录")
    assert em._cursor == -1  # 没有任何步骤被推进
    # 真实步骤仍能正常推进
    em.step_by_name("拼接/转场后处理")
    assert em._cursor == 0
    em.step_by_name("编码导出")
    em.done(result="/x.mp4")
    assert em.progress == 1.0
    # 确认没有出现过 TTS/字幕 的 step 事件（即无假进度）
    step_names = [ev[1].get("step_name") for ev in c.events if ev[0] == "step"]
    assert "TTS 旁白" not in step_names
    assert "字幕烧录" not in step_names
    assert "拼接/转场后处理" in step_names
    assert "编码导出" in step_names


def test_emitter_dynamic_progress_matches_step_count():
    # 仅 TTS 开启：4 步（TTS 旁白生成后仍需混流，故含「BGM/混流」），按列表顺序推进进度应等分
    steps = build_synth_steps({"audio": True})
    assert steps == ["拼接/转场后处理", "TTS 旁白", "BGM/混流", "编码导出"]
    c = _Collector()
    em = ProgressEmitter("t2", trace_id="def", steps=steps, model="ffmpeg", publish_fn=c)
    em.start()
    for i, name in enumerate(steps):
        em.step_by_name(name)
        expected = (i + 1) / len(steps)
        assert abs(em.progress - expected) < 1e-6, \
            "step %r 进度应为 %.2f，实为 %.2f" % (name, expected, em.progress)
    em.done(result="/y.mp4")
    assert em.progress == 1.0
