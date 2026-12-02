# -*- coding: utf-8 -*-
"""回归：图生图自定义工作流支持前台「放大倍数」(scale) 注入（2026-09-12）。

背景（用户反馈）：高清放大模板里「放大倍数」PrimitiveFloat 节点应能绑定到
高清放大页面的放大倍数。前端放开后会把节点值写成 {{scale}}，但后端模板分支
此前既没把 scale 传进 _comfy_img2img_custom，values 里也没有 scale 键 →
占位符填不进，前台选 2x/4x 不生效。

本测试隔离 ComfyUI（monkeypatch 上传/归一化/注入/执行），只验证：
  _comfy_img2img_custom(..., scale=N) → 工作流里 {{scale}} 被填成 float(N)。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402


def _make_wf():
    return {
        "9": {"class_type": "LoadImage", "inputs": {"image": "src.png"}},
        "14": {"class_type": "PrimitiveFloat", "inputs": {"value": "{{scale}}"},
               "_meta": {"title": "放大倍数"}},
    }


def _run_with_scale(monkeypatch, scale):
    monkeypatch.setattr(ai_local, "_upload_to_comfy", lambda p: "up.png")
    monkeypatch.setattr(ai_local, "_normalize_comfy_workflow", lambda w: w)
    monkeypatch.setattr(ai_local, "_inject_t2i_prompts", lambda w, p, n="": w)
    cap = {}

    def fake_run(wf, timeout, output_dir=None, on_tick=None):
        cap["wf"] = wf
        return {"images": []}

    monkeypatch.setattr(ai_local, "_comfy_run", fake_run)
    ai_local._comfy_img2img_custom(
        _make_wf(), "local.png", "a cat", negative="bad",
        strength=0.25, steps=6, cfg=1.0, seed=123,
        sampler="euler", scheduler="normal", denoise=0.25,
        timeout=5, scale=scale,
    )
    return cap["wf"]


def test_scale_placeholder_filled(monkeypatch):
    """前台放大倍数 4 → {{scale}} 填成 4.0（整串占位符保留数值类型）。"""
    wf = _run_with_scale(monkeypatch, 4)
    assert wf["14"]["inputs"]["value"] == 4.0, "{{scale}} 应被填成 4.0（前台放大倍数）"
    assert wf["9"]["inputs"]["image"] == "up.png", "源图应先上传并注入 LoadImage"


def test_scale_default_is_one(monkeypatch):
    """未传 scale（旧调用方/未绑定）→ 缺省 1.0，不影响既有模板。"""
    wf = _run_with_scale(monkeypatch, None)
    assert wf["14"]["inputs"]["value"] == 1.0, "未传 scale 时缺省 1.0"


def test_scale_accepts_int_from_form(monkeypatch):
    """前端 Form 传的是 int（2/4），后端应转成 float 供 PrimitiveFloat 使用。"""
    wf = _run_with_scale(monkeypatch, 2)
    assert wf["14"]["inputs"]["value"] == 2.0
    assert isinstance(wf["14"]["inputs"]["value"], float), "应为 float（PrimitiveFloat 期望 FLOAT）"


def test_router_wires_scale_into_template_branch():
    """静态契约：/t2i/edit 必须接收 scale（Form）并传进模板分支 _comfy_img2img_custom。

    防止日后有人把这一行改回去（否则前端绑定 {{scale}} 会静默失效）。
    """
    import re
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "routers.py"), encoding="utf-8") as f:
        src = f.read()
    assert re.search(r"scale:\s*int\s*=\s*Form\(", src), "/t2i/edit 应通过 Form 接收 scale"
    assert ('body.get("scale"' in src) or ("body.get('scale'" in src), "应把 scale 写入 body"
    idx = src.find("_comfy_img2img_custom(")
    assert idx > 0, "未找到 _comfy_img2img_custom 调用"
    seg = src[idx:idx + 800]
    assert "scale=scale" in seg, "模板分支必须把 scale 传进 _comfy_img2img_custom，实际片段：" + seg[-200:]

