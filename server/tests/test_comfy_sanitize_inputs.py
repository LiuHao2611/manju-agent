"""回归测试：按 /object_info 净化导入的旧版 widget 值。

根因：ComfyUI /prompt validate 只校验 required 是否存在，**不校验类型和取值范围**。
导入自其它版本节点的旧值（mask_blur='simple'、seam_fix_denoise=1024、
force_uniform_tiles='None'、mode_type='euler'、scheduler=6）能通过校验，却在节点
执行时被当成荒谬参数 → 算出超大 tile / 显存爆炸 OOM。表现为「同样的工作流在
ComfyUI UI 里能跑，导入 manju 就 OOM」——因为 ComfyUI UI 加载时会按当前节点定义
净化 widget，manju 之前缺失这步。

修复（server/ai_local.py）：新增 _comfy_input_specs / _coerce_input_value /
_sanitize_comfy_inputs，并在 _normalize_comfy_workflow 末尾调用。
"""
import os
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_local  # noqa: E402


def _comfy_online():
    """净化/导入测试需 ComfyUI 在线取 /object_info；离线则优雅跳过。"""
    try:
        urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=3)
        return True
    except Exception:
        return False

# DB tpl_1dc29df5 节点 5 (UltimateSDUpscale) 的真实旧值（用户导入的 API 格式原值）
LEGACY_USUO_INPUTS = {
    "image": ["4", 0],           # link，必须原样保留
    "model": ["2", 0],
    "positive": ["6", 0],
    "negative": ["1", 0],
    "vae": ["9", 0],
    "upscale_model": ["19", 0],
    "upscale_by": ["10", 0],
    "seed": ["3", 0],
    "steps": 2,
    "cfg": 999,
    "sampler_name": "fixed",      # 非法：不在枚举选项里
    "scheduler": 6,               # 非法：当前是字符串枚举
    "denoise": 1,
    "mode_type": "euler",         # 非法：枚举是 [Linear, Chess, None]
    "tile_width": ["13", 1],
    "tile_height": ["20", 1],
    "mask_blur": "simple",        # 非法：当前是 INT
    "tile_padding": 0.25,         # 非法：当前是 INT
    "seam_fix_mode": "Linear",
    "seam_fix_denoise": 1024,     # 荒谬：FLOAT 但远超取值范围(应 0~1)
    "seam_fix_width": 1024,
    "seam_fix_mask_blur": 16,
    "seam_fix_padding": 64,
    "force_uniform_tiles": "None",  # 非法：当前是 BOOLEAN
    "tiled_decode": 1,              # 非法：当前是 BOOLEAN
    "batch_size": 1,
}


def test_sanitize_fixes_legacy_usuo_values():
    """旧值必须被净化成当前节点定义允许的类型/选项/范围。"""
    if not _comfy_online():
        pytest.skip("需 ComfyUI 在线取 /object_info 才能净化")
    wf = {
        "5": {"class_type": "UltimateSDUpscale", "inputs": dict(LEGACY_USUO_INPUTS)},
    }
    out, fixed = ai_local._sanitize_comfy_inputs(wf)
    inp = out["5"]["inputs"]

    # 1. link 必须原样保留（不被当成标量误改）
    assert inp["image"] == ["4", 0], "link 被破坏: %r" % inp["image"]
    assert inp["tile_width"] == ["13", 1], "link 被破坏: %r" % inp["tile_width"]

    # 2. 类型必须正确（这是 OOM 的直接原因）
    assert isinstance(inp["mask_blur"], int) and not isinstance(inp["mask_blur"], bool), \
        "mask_blur 应为 INT, got %r" % inp["mask_blur"]
    assert isinstance(inp["tile_padding"], int) and not isinstance(inp["tile_padding"], bool), \
        "tile_padding 应为 INT, got %r" % inp["tile_padding"]
    assert isinstance(inp["force_uniform_tiles"], bool), \
        "force_uniform_tiles 应为 BOOLEAN, got %r" % inp["force_uniform_tiles"]
    assert isinstance(inp["tiled_decode"], bool), \
        "tiled_decode 应为 BOOLEAN, got %r" % inp["tiled_decode"]

    # 3. 枚举值必须落在合法选项内
    specs = ai_local._comfy_input_specs("UltimateSDUpscale")
    for name in ("mode_type", "sampler_name", "scheduler", "seam_fix_mode"):
        spec = specs.get(name)
        assert spec and isinstance(spec[0], list), "%s 应为枚举, got %r" % (name, spec)
        assert inp[name] in spec[0], "%s=%r 不在选项 %s 内" % (name, inp[name], spec[0])

    # 4. seam_fix_denoise 必须回到 0~1 的合理范围（1024 会导致显存爆炸）
    assert isinstance(inp["seam_fix_denoise"], float), \
        "seam_fix_denoise 应为 FLOAT, got %r" % inp["seam_fix_denoise"]
    assert 0.0 <= inp["seam_fix_denoise"] <= 1.0, \
        "seam_fix_denoise 应落在 0~1, got %r（这是 OOM 根因）" % inp["seam_fix_denoise"]

    # 5. 合法原值不得被改动（steps=2 / denoise=1 / seam_fix_width=1024 等本就合法）
    assert inp["steps"] == 2, "合法值 steps 被误改: %r" % inp["steps"]
    assert inp["seam_fix_width"] == 1024, "合法值 seam_fix_width 被误改: %r" % inp["seam_fix_width"]
    assert inp["seam_fix_mask_blur"] == 16, "合法值 被误改: %r" % inp["seam_fix_mask_blur"]
    # 注意：seam_fix_mode='Linear' 是旧版值（当前选项为 None/Band Pass/Half Tile…），
    # 应被纠正为合法项，故不列入"不被改动"；其合法性由上面断言 3 覆盖。

    # 6. 确实产生了纠正记录
    assert fixed, "sanitize 未产生任何纠正记录（净化没生效）"
    fixed_names = {f["input"] for f in fixed}
    for must_fix in ("mask_blur", "tile_padding", "seam_fix_denoise",
                     "force_uniform_tiles", "mode_type", "scheduler", "seam_fix_mode"):
        assert must_fix in fixed_names, "%s 应被纠正" % must_fix


def test_sanitize_keeps_valid_values_untouched():
    """全是合法值的工作流应零改动（避免误伤用户精心调好的参数）。"""
    wf = {
        "9": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
        "10": {"class_type": "PrimitiveFloat", "inputs": {"value": 1.5}},
    }
    out, fixed = ai_local._sanitize_comfy_inputs(wf)
    assert out["9"]["inputs"]["vae_name"] == "flux2-vae.safetensors"
    assert out["10"]["inputs"]["value"] == 1.5
    assert fixed == [], "合法值被误改: %s" % fixed


def test_sanitize_via_normalize_workflow():
    """_normalize_comfy_workflow 必须自动带上净化（端到端入口）。"""
    if not _comfy_online():
        pytest.skip("需 ComfyUI 在线取 /object_info 才能净化")
    wf = {
        "5": {"class_type": "UltimateSDUpscale", "inputs": dict(LEGACY_USUO_INPUTS)},
        "30": {"class_type": "SaveImage", "inputs": {"filename_prefix": "manju"}},
    }
    out = ai_local._normalize_comfy_workflow(wf)
    inp = out["5"]["inputs"]
    assert isinstance(inp["mask_blur"], int), "normalize 未净化: %r" % inp["mask_blur"]
    assert 0.0 <= inp["seam_fix_denoise"] <= 1.0, \
        "normalize 未净化 seam_fix_denoise: %r" % inp["seam_fix_denoise"]


def test_sanitize_preserves_placeholders():
    """回归测试：sanitize 必须保留 {{key}} 占位符原样（2026-09-02 任务 acc31b39 复现）。

    根因：用户把 EmptyLatentImage.width/height/batch_size 绑定到前台表单（值变成
    '{{width}}'/'{{height}}'/'{{batch_size}}'）。提交时 _sanitize_comfy_inputs 把
    '{{width}}' 当成"非整数 INT"自动改成 opt['default']=512 → {{width}} 没了 →
    _fill_placeholders 找不到占位符 → 用户传的 1024+9:16 完全失效（出图仍是 512x512）。

    修复：_coerce_input_value 入口跳过整串 {{...}} 占位符。
    """
    wf = {
        "28": {"class_type": "EmptyLatentImage", "inputs": {
            "width": "{{width}}",
            "height": "{{height}}",
            "batch_size": "{{batch_size}}",
        }},
    }
    out, fixed = ai_local._sanitize_comfy_inputs(wf)
    inp = out["28"]["inputs"]

    # 1. 占位符必须原样保留（绝对不能被替换成 default）
    assert inp["width"] == "{{width}}", \
        "{{width}} 被 sanitize 静默替换成 %r（占位符跳过逻辑没生效）" % inp["width"]
    assert inp["height"] == "{{height}}", \
        "{{height}} 被 sanitize 静默替换成 %r" % inp["height"]
    assert inp["batch_size"] == "{{batch_size}}", \
        "{{batch_size}} 被 sanitize 静默替换成 %r" % inp["batch_size"]

    # 2. 占位符值不得被计入 fixed 列表（不是"被纠正"的旧值，是合法占位符）
    fixed_inputs = {f["input"] for f in fixed}
    assert "width" not in fixed_inputs, "占位符被错记成已纠正: %s" % fixed
    assert "height" not in fixed_inputs, "占位符被错记成已纠正: %s" % fixed
    assert "batch_size" not in fixed_inputs, "占位符被错记成已纠正: %s" % fixed

    # 3. 端到端：经 _normalize_comfy_workflow 后占位符仍保留（最终交给 _fill_placeholders）
    out2 = ai_local._normalize_comfy_workflow(wf)
    inp2 = out2["28"]["inputs"]
    assert inp2["width"] == "{{width}}", "normalize 后占位符丢失: %r" % inp2["width"]
    assert inp2["height"] == "{{height}}", "normalize 后占位符丢失: %r" % inp2["height"]
    assert inp2["batch_size"] == "{{batch_size}}", "normalize 后占位符丢失: %r" % inp2["batch_size"]


def test_sanitize_preserves_placeholder_with_whitespace():
    """占位符前后允许空白（与 _PLACEHOLDER_RE=r'\\s*\\{\\{(\\w+)\\}\\}\\s*' 一致）。"""
    wf = {
        "28": {"class_type": "EmptyLatentImage", "inputs": {
            "width": " {{width}} ",  # 整串首尾有空白
        }},
    }
    out, fixed = ai_local._sanitize_comfy_inputs(wf)
    assert out["28"]["inputs"]["width"] == " {{width}} ", \
        "带空白的占位符被改: %r" % out["28"]["inputs"]["width"]


def test_sanitize_does_not_match_partial_placeholder():
    """非整串的占位符（如 'hello {{world}}' 嵌入式）不算占位符，
    sanitize 仍然按字符串校验（嵌入式占位符由 _fill_placeholders 走 sub 路径处理）。"""
    wf = {
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "prefix {{nope}} suffix"}},
    }
    out, fixed = ai_local._sanitize_comfy_inputs(wf)
    # 嵌入式占位符属合法字符串，不应触发 STRING 类型的 coerce
    assert out["5"]["inputs"]["text"] == "prefix {{nope}} suffix", \
        "嵌入式占位符被误改: %r" % out["5"]["inputs"]["text"]


if __name__ == "__main__":
    test_sanitize_fixes_legacy_usuo_values()
    test_sanitize_keeps_valid_values_untouched()
    test_sanitize_via_normalize_workflow()
    test_sanitize_preserves_placeholders()
    test_sanitize_preserves_placeholder_with_whitespace()
    test_sanitize_does_not_match_partial_placeholder()
    print("PASS")