"""回归测试：新式采样链（CFGGuider / SamplerCustomAdvanced，Flux2 架构）的提示词注入。

背景（2026-09-06）：用户导入工作流「图像编辑固定尺寸.json」（Flux2 新式链：
SamplerCustomAdvanced + CFGGuider + ReferenceLatent，**没有 KSampler**）。
_inject_t2i_prompts 旧实现只认 KSampler.positive/negative 直连的 CLIPTextEncode，
找不到 KSampler 直接 return → 用户在图生图页面打的前台提示词被**静默忽略**，
实际用的是模板里硬编码的默认词。

配套：节点 text 也可在模板管理里绑成 {{prompt}}/{{negative}} 占位符（由
_fill_placeholders 填充）；_inject_t2i_prompts 对占位符节点跳过，两者不冲突。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intent_engine.translator import _fill_placeholders  # noqa: E402
import ai_local  # noqa: E402

REAL_WF_PATH = r"D:/AI/json/宗师工作流们/图像编辑固定尺寸.json"


def _new_style_wf(clip_text="模板硬编码的默认词"):
    """最小新式链：CLIPTextEncode → (ReferenceLatent → CFGGuider.positive,
    ConditioningZeroOut → ReferenceLatent → CFGGuider.negative) → SamplerCustomAdvanced。"""
    return {
        "5": {"class_type": "CLIPTextEncode",
              "inputs": {"text": clip_text, "clip": ["4", 0]}},
        "10": {"class_type": "ConditioningZeroOut",
               "inputs": {"conditioning": ["5", 0]}},
        "94": {"class_type": "ReferenceLatent",
               "inputs": {"conditioning": ["5", 0], "latent": ["93", 0]}},
        "92": {"class_type": "ReferenceLatent",
               "inputs": {"conditioning": ["10", 0], "latent": ["93", 0]}},
        "2": {"class_type": "CFGGuider",
              "inputs": {"model": ["18", 0], "positive": ["94", 0], "negative": ["92", 0], "cfg": 1}},
        "14": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["17", 0], "guider": ["2", 0], "sampler": ["1", 0],
                          "sigmas": ["15", 0], "latent_image": ["164", 0]}},
    }


def test_traces_through_passthrough_to_clip():
    """CFGGuider.positive → ReferenceLatent → CLIPTextEncode 能回溯到源头。"""
    node = ai_local._trace_conditioning_to_text(_new_style_wf(), ["94", 0])
    assert node is not None and node.get("class_type") == "CLIPTextEncode"


def test_inject_prompt_into_guider_chain():
    """前台提示词注入新式链：CLIPTextEncode.text 被覆盖。"""
    out = ai_local._inject_t2i_prompts(_new_style_wf(), "一个新的提示词", "")
    assert out["5"]["inputs"]["text"] == "一个新的提示词"


def test_negative_shared_node_not_overwritten():
    """正负回溯到同一 CLIPTextEncode（negative 经 ZeroOut 绕回）时，负向不覆盖正向。"""
    out = ai_local._inject_t2i_prompts(_new_style_wf(), "正向词", "负向词")
    assert out["5"]["inputs"]["text"] == "正向词", "共享节点的负向注入冲掉了正向词"


def test_traditional_ksampler_still_works():
    """回归保护：传统 KSampler 直连链不受影响。"""
    wf = {
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "old", "clip": ["4", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "bad", "clip": ["4", 0]}},
        "3": {"class_type": "KSampler",
              "inputs": {"seed": 1, "steps": 20, "cfg": 7, "sampler_name": "euler",
                         "scheduler": "normal", "denoise": 1.0,
                         "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                         "latent_image": ["5", 0]}},
    }
    out = ai_local._inject_t2i_prompts(wf, "new-p", "new-n")
    assert out["6"]["inputs"]["text"] == "new-p"
    assert out["7"]["inputs"]["text"] == "new-n"


def test_bound_placeholder_not_overwritten_but_filled():
    """text 绑成 {{prompt}}（模板管理绑定功能）时：注入跳过、占位符被前台提示词填充。"""
    wf = _new_style_wf(clip_text="{{prompt}}")
    out = ai_local._inject_t2i_prompts(wf, "覆盖词", "")
    assert out["5"]["inputs"]["text"] == "{{prompt}}", "占位符节点被注入覆盖，绑定失效"
    filled = _fill_placeholders(out, {"prompt": "前台提示词", "negative": ""})
    assert filled["5"]["inputs"]["text"] == "前台提示词"


def test_real_workflow_guider_chain_injection():
    """用户真实工作流（CFGGuider 链）端到端：注入 + 绑定占位符两条路都通。

    需 ComfyUI（:8188）在线（strict 转换要查 /object_info）；离线则跳过。
    """
    if not os.path.exists(REAL_WF_PATH):
        print("skip: 真实工作流文件不存在")
        return
    import urllib.error
    import urllib.request

    try:
        urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=3)
    except Exception:
        print("skip: ComfyUI 离线，strict 转换无法进行")
        return
    with open(REAL_WF_PATH, encoding="utf-8") as f:
        wf = ai_local._ui_save_to_api_nodes(json.load(f), strict=True)
    # 路线 A：不绑定，靠注入
    out = ai_local._inject_t2i_prompts(json.loads(json.dumps(wf)), "史诗级构图测试", "")
    texts = [n["inputs"]["text"] for n in out.values()
             if "CLIPTextEncode" in (n.get("class_type") or "")]
    assert texts and all(t == "史诗级构图测试" for t in texts), texts
    # 路线 B：绑定（text={{prompt}}），走占位符填充
    wf_b = json.loads(json.dumps(wf))
    for n in wf_b.values():
        if "CLIPTextEncode" in (n.get("class_type") or ""):
            n["inputs"]["text"] = "{{prompt}}"
    filled = _fill_placeholders(ai_local._inject_t2i_prompts(wf_b, "绑定路线", ""), {"prompt": "绑定路线"})
    texts_b = [n["inputs"]["text"] for n in filled.values()
               if "CLIPTextEncode" in (n.get("class_type") or "")]
    assert texts_b and all(t == "绑定路线" for t in texts_b), texts_b


def test_check_param_no_false_positive_on_guider_chain():
    """check-params 不再对新式链误报「提示词无法注入」。"""
    issues = ai_local._check_param_injection(_new_style_wf(), {"prompt": "abc"})
    prompt_issues = [i for i in issues if i.get("param") == "prompt"]
    assert not prompt_issues, prompt_issues


if __name__ == "__main__":
    import pytest

    sys.exit(pytest.main([__file__, "-v"]))
