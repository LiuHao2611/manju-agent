# -*- coding: utf-8 -*-
"""文生图模板化逻辑验证（机器判定，零网络依赖）。

验证点：
1. basic 模板：txt2img_generate 把模板的 sampler/checkpoint/loras/style_suffix 正确下发，
   且最终提示词包含风格后缀（多风格）。
2. custom 模板：_comfy_text2img_custom 把 {{占位符}} 正确替换为真实值（任意模型/流程）。
3. 占位符填充：导入的 ComfyUI 工作流里 {{prompt}}/{{seed}}/{{steps}} 等被替换为真实值。
"""
import os, sys, json, types

SERVER = os.path.join(os.path.dirname(__file__), "..", "server")
sys.path.insert(0, os.path.abspath(SERVER))

import ai_local

calls = {"basic": None, "custom": None, "custom_wf": None}


def fake_comfy_text2img(prompt, width=1280, height=720, steps=20, cfg=7.0,
                        seed=-1, timeout=240, negative=None, sampler="euler",
                        scheduler="normal", checkpoint=None, loras=None, denoise=1.0):
    calls["basic"] = dict(prompt=prompt, negative=negative, width=width, height=height,
                          steps=steps, cfg=cfg, seed=seed, sampler=sampler, scheduler=scheduler,
                          checkpoint=checkpoint, loras=loras, denoise=denoise)
    p = os.path.join(ai_local.OUTPUTS, "fake_basic.png")
    open(p, "w").close()
    return p


def fake_comfy_run(wf, timeout=600, output_dir=None):
    # 捕获「已填充占位符」的工作流（_comfy_text2img_custom 在调用前已完成占位符替换）
    calls["custom"] = dict(wf=wf)
    calls["custom_wf"] = wf
    p = os.path.join(ai_local.OUTPUTS, "fake_custom.png")
    open(p, "w").close()
    return p


# 避免真实联网翻译
def fake_translate(prompt, style="写实", orchestrator="ollama"):
    return {"final_prompt": prompt, "negative_prompt": ""}


ai_local._comfy_text2img = fake_comfy_text2img
ai_local._comfy_run = fake_comfy_run
ai_local._translate_t2i_prompt = fake_translate
ai_local._dict_fallback_translate = lambda p, n, s: (p, n)  # 隔离翻译，专注模板逻辑
ai_local._call_online_llm = lambda *a, **k: {"final_prompt": a[0] if a else "", "negative_prompt": ""}


def assert_eq(name, got, exp):
    if got != exp:
        print("FAIL %s: got=%r exp=%r" % (name, got, exp))
        sys.exit(1)
    print("PASS %s = %r" % (name, got))


# ---- 1. basic 模板路由（多风格：采样器/底模/LoRA/风格后缀）----
tpl_basic = {"id": "t1", "name": "测试动漫", "mode": "basic", "checkpoint": "my_ck.safetensors",
             "sampler": "dpmpp_2m", "scheduler": "karras", "loras": [{"name": "anime_lora.safetensors", "strength": 0.8}],
             "style_suffix": "anime style, vibrant colors", "negative": "bad", "steps": 25, "cfg": 7.5}
res = ai_local.txt2img_generate("一只猫", negative="", width=832, height=1024, steps=20, cfg=7.0,
                                count=1, seed=42, enhance=False, orchestrator="none", style="动漫",
                                template=tpl_basic)
b = calls["basic"]
assert_eq("basic.sampler", b["sampler"], "dpmpp_2m")
assert_eq("basic.checkpoint", b["checkpoint"], "my_ck.safetensors")
assert_eq("basic.loras", b["loras"], [{"name": "anime_lora.safetensors", "strength": 0.8}])
assert "anime style, vibrant colors" in b["prompt"], "风格后缀未追加到提示词"
assert "一只猫" in b["prompt"], "原始提示词丢失"
assert_eq("basic.negative", b["negative"], "bad")
assert_eq("result.model", res["model"], "my_ck.safetensors")
assert_eq("result.template", res["template"], "t1")

# ---- 2. custom 模板占位符填充（任意模型/流程）----
cfg_node = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{checkpoint}}"}}
clip_node = {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["4", 1]}}
neg_node = {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}", "clip": ["4", 1]}}
ks = {"class_type": "KSampler", "inputs": {"seed": "{{seed}}", "steps": "{{steps}}", "cfg": "{{cfg}}",
       "sampler_name": "{{sampler}}", "scheduler": "{{scheduler}}", "denoise": "{{denoise}}",
       "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}}
lat = {"class_type": "EmptyLatentImage", "inputs": {"width": "{{width}}", "height": "{{height}}", "batch_size": 1}}
wf = {"4": cfg_node, "5": lat, "6": clip_node, "7": neg_node, "3": ks}
tpl_custom = {"id": "t2", "name": "自定义工作流", "mode": "custom", "workflow": wf,
              "checkpoint": "custom_ck.safetensors", "sampler": "euler", "scheduler": "normal",
              "style_suffix": "", "negative": "", "steps": 30, "cfg": 6.0, "width": 768, "height": 768}
res2 = ai_local.txt2img_generate("赛博朋克城市", negative="", width=768, height=768, steps=30, cfg=6.0,
                                 count=1, seed=7, enhance=False, orchestrator="none", style="写实",
                                 template=tpl_custom)
assert_eq("result.model(custom)", res2["model"], "custom(自定义工作流)")
# 占位符填充检查：节点字典里不应残留 {{...}}
filled = calls["custom_wf"]
raw = json.dumps(filled, ensure_ascii=False)
assert "{{" not in raw, "工作流仍含未替换占位符: " + raw
# 直接检查各节点占位符是否被正确替换
clip_text = filled["6"]["inputs"]["text"]
assert_eq("custom.prompt_filled", clip_text, "赛博朋克城市")
ks_inputs = filled["3"]["inputs"]
assert_eq("custom.seed_filled", str(ks_inputs["seed"]), "7")
assert_eq("custom.steps_filled", str(ks_inputs["steps"]), "30")
assert_eq("custom.cfg_filled", str(ks_inputs["cfg"]), "6.0")
assert_eq("custom.sampler_filled", ks_inputs["sampler_name"], "euler")
assert_eq("custom.width_filled", str(filled["5"]["inputs"]["width"]), "768")
assert_eq("custom.ckpt_filled", filled["4"]["inputs"]["ckpt_name"], "custom_ck.safetensors")

print("\nALL T2I TEMPLATE LOGIC TESTS PASSED")
