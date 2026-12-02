"""参考图生成 · 工作流适配器（P1 参考图生成「可自定义 / 可切换」引擎）。

设计目标（对应需求：生成参考图功能要有自己的可自定义、可选择、可变更的工作流，
兼容目前主流的文生图(T2I)/图生图(I2I)/节点/模型/LoRA）：

- 不再把工作流写死成 CheckpointLoaderSimple，而是**自动识别**任意 ComfyUI API 格式工作流的结构，
  把"提示词/负向/种子/步数/CFG/尺寸/LoRA/初始图"等意图注入到对应节点；
- 兼容主流底模加载方式：CheckpointLoaderSimple / CheckpointLoader / CheckpointLoaderGGUF（checkpoint 类）
  以及 UNETLoader + CLIPLoader + VAELoader（unet / diffusers 类）；
- 兼容 LoRA 节点（LoraLoader / LoraLoaderModelOnly）；
- 兼容 T2I（EmptyLatentImage）与 I2I（LoadImage + VAEEncode）；
- 导入的工作流（API 格式 JSON）只要结构合法即可被识别并使用；
- 生成时产出 render_plan（模板/模型/节点/参数），供前台可视化后台生成过程。

识别策略：从 KSampler 反向追溯 model / positive / negative / latent_image 链路，
顺藤摸瓜定位底模加载器、LoRA 节点、CLIPTextEncode、EmptyLatentImage/LoadImage，
不依赖任何"语义占位符"，纯靠节点 class_type 与连线拓扑，最大化兼容任意工作流。
"""
import copy
import json
import os

from db import get_conn, fetch_one

# 工作流里"负责出最终图像"的输出节点（优先 SaveImage / PreviewImage）
_OUTPUT_CLASSES = ("SaveImage", "PreviewImage", "ImageSave")
# 采样器节点
_SAMPLER_CLASSES = ("KSampler", "KSamplerAdvanced")
# 底模加载器：checkpoint 类（单一节点即提供 MODEL/CLIP/VAE）
_CHECKPOINT_LOADERS = ("CheckpointLoaderSimple", "CheckpointLoader", "CheckpointLoaderGGUF")
# 底模加载器：unet 类（UNETLoader 只提供 MODEL，CLIP/VAE 通常另由 CLIPLoader/VAELoader 提供）
_UNET_LOADERS = ("UNETLoader",)
# 在 model 链路里"透传 MODEL"并夹带 LoRA 的节点
_LORA_LOADERS = ("LoraLoader", "LoraLoaderModelOnly")

# 关键节点必须具备的连线输入（缺失即断链，ComfyUI 校验直接 400）：
# 用于 find_broken_links / repair_broken_links 自动补连，兼容漏连线的导出工作流
_REQUIRED_LINK_INPUTS = {
    "VAEDecode": ("samples",),
    "SaveImage": ("images",),
    "PreviewImage": ("images",),
    "KSampler": ("latent_image",),
    "KSamplerAdvanced": ("latent_image",),
}


# 内置默认工作流：SD1.5 checkpoint 文生图（写死时期的等价物，底模用 <AUTO> 交由 discover_weight 兜底）
DEFAULT_REFERENCE_WORKFLOW = {
    "3": {"class_type": "KSampler", "inputs": {
        "seed": 0, "steps": 28, "cfg": 8.5, "sampler_name": "euler",
        "scheduler": "normal", "denoise": 1.0,
        "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
        "latent_image": ["5", 0]}},
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "<AUTO>"}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 1024, "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "ref"}},
}

# 占位符（底模名留空时由 discover_weight 自动挑选，避免写死导致的"模型不存在"报错）
_AUTO_TOKENS = ("<AUTO>", "", None)


def _parse_setting_value(raw):
    if raw is None:
        return None
    if isinstance(raw, (dict, list, int, float, bool)):
        return raw
    try:
        v = json.loads(raw)
    except Exception:
        return raw
    # 容错双重编码（旧前端曾 JSON.stringify 后再交后端 json.dumps）：解出字符串再试一次
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return v
    return v


def _first_string_input_key(node):
    """未知底模加载器：取第一个字符串类型输入作为名称键（尽力兼容）。"""
    for k, v in (node.get("inputs") or {}).items():
        if isinstance(v, str):
            return k
    return None


def _trace_model_chain(nodes, link):
    """从 KSampler.model 出发，逆推 model 链路，返回 (底模加载器描述, [LoRA 节点描述])。"""
    loader = None
    loras = []
    seen = set()
    cur = link
    while isinstance(cur, list) and len(cur) >= 1:
        nid = cur[0]
        if nid in seen:
            break
        seen.add(nid)
        node = nodes.get(nid)
        if node is None:
            break
        ct = node.get("class_type")
        if ct in _LORA_LOADERS:
            loras.append({
                "node": nid, "class_type": ct,
                "lora_key": "lora_name",
                "strength_model_key": "strength_model",
                "strength_clip_key": "strength_clip",
            })
            cur = (node.get("inputs") or {}).get("model")
            continue
        if ct in _CHECKPOINT_LOADERS:
            loader = {"node": nid, "class_type": ct, "name_key": "ckpt_name", "type": "checkpoint"}
            break
        if ct in _UNET_LOADERS:
            loader = {"node": nid, "class_type": ct, "name_key": "unet_name", "type": "unet"}
            break
        # 其它透传 MODEL 的节点（如二次采样包装）：继续沿 model 输入走
        nxt = (node.get("inputs") or {}).get("model")
        if nxt is not None:
            cur = nxt
            continue
        # 无法继续：把当前节点当作未知底模加载器（用首个字符串输入作为名称键）
        loader = {"node": nid, "class_type": ct, "name_key": _first_string_input_key(node), "type": "unknown"}
        break
    return loader, loras


def _trace_latent(nodes, link):
    """识别潜在空间来源：T2I(EmptyLatentImage) 或 I2I(LoadImage→VAEEncode)。"""
    if not (isinstance(link, list) and len(link) >= 1):
        return None
    nid = link[0]
    node = nodes.get(nid)
    if node is None:
        return None
    ct = node.get("class_type")
    if ct == "EmptyLatentImage":
        return {"mode": "t2i", "node": nid,
                "width_key": "width", "height_key": "height", "batch_key": "batch_size"}
    if ct == "VAEEncode":
        pix = (node.get("inputs") or {}).get("pixels")
        img_node = pix[0] if isinstance(pix, list) and len(pix) >= 1 else None
        in_node = nodes.get(img_node) if img_node else None
        if in_node and in_node.get("class_type") == "LoadImage":
            return {"mode": "i2i", "node": img_node, "image_key": "image", "vae_node": nid}
        return {"mode": "i2i", "node": nid, "image_key": None, "vae_node": nid}
    if ct == "LoadImage":
        return {"mode": "i2i", "node": nid, "image_key": "image", "vae_node": None}
    return {"mode": "unknown", "node": nid}


def analyze_workflow(wf):
    """识别工作流结构，返回可注入的节点映射与当前参数快照。

    返回 dict：{sampler, output_node, model_loader, loras, positive, negative, latent, params}
    """
    nodes = wf or {}
    by_class = {}
    for nid, node in nodes.items():
        by_class.setdefault((node or {}).get("class_type"), []).append(nid)

    samplers = [nid for nid in nodes if (nodes[nid] or {}).get("class_type") in _SAMPLER_CLASSES]
    sampler = samplers[0] if samplers else None
    output_node = None
    for c in _OUTPUT_CLASSES:
        if by_class.get(c):
            output_node = by_class[c][0]
            break

    analysis = {
        "sampler": sampler, "output_node": output_node,
        "model_loader": None, "loras": [], "positive": None, "negative": None,
        "latent": None, "params": {},
    }
    if sampler is None:
        return analysis

    s_in = (nodes[sampler] or {}).get("inputs", {})

    pos = s_in.get("positive")
    if isinstance(pos, list) and len(pos) >= 1:
        analysis["positive"] = {"node": pos[0], "text_key": "text"}
    neg = s_in.get("negative")
    if isinstance(neg, list) and len(neg) >= 1:
        analysis["negative"] = {"node": neg[0], "text_key": "text"}

    analysis["model_loader"], analysis["loras"] = _trace_model_chain(nodes, s_in.get("model"))
    analysis["latent"] = _trace_latent(nodes, s_in.get("latent_image"))
    analysis["params"] = _extract_params(nodes, analysis)
    return analysis


def _extract_params(nodes, a):
    p = {}
    if a["model_loader"]:
        ml = nodes[a["model_loader"]["node"]]
        p["model"] = {
            "type": a["model_loader"]["type"],
            "name": (ml.get("inputs") or {}).get(a["model_loader"]["name_key"]),
        }
    if a["sampler"]:
        sin = (nodes[a["sampler"]] or {}).get("inputs", {})
        p["sampler"] = {
            "class_type": (nodes[a["sampler"]] or {}).get("class_type"),
            "seed": sin.get("seed"), "steps": sin.get("steps"), "cfg": sin.get("cfg"),
            "denoise": sin.get("denoise"), "sampler_name": sin.get("sampler_name"),
            "scheduler": sin.get("scheduler"),
        }
    if a["positive"]:
        p["positive"] = (nodes[a["positive"]["node"]].get("inputs") or {}).get("text")
    if a["negative"]:
        p["negative"] = (nodes[a["negative"]["node"]].get("inputs") or {}).get("text")
    if a["latent"]:
        if a["latent"]["mode"] == "t2i":
            li = (nodes[a["latent"]["node"]] or {}).get("inputs", {})
            p["size"] = {"width": li.get("width"), "height": li.get("height")}
        else:
            p["size"] = {"width": None, "height": None, "mode": a["latent"]["mode"]}
    p["loras"] = []
    for l in a["loras"]:
        li = (nodes[l["node"]] or {}).get("inputs", {})
        p["loras"].append({
            "name": li.get("lora_name"),
            "strength_model": li.get("strength_model"),
            "strength_clip": li.get("strength_clip"),
        })
    return p


def _default_unet_name():
    from comfy_env import discover_weight
    return discover_weight("unet", ["*.safetensors", "*.pt", "*.ckpt", "*.bin", "*.gguf"],
                           what="UNET 权重")


def _default_unknown_name(class_type):
    from comfy_env import discover_weight
    # 未知底模加载器：尽力从常见子目录扫描一个权重名
    for sub, pat in (("unet", ["*.safetensors", "*.pt", "*.ckpt", "*.bin", "*.gguf"]),
                     ("checkpoints", ["*.safetensors", "*.ckpt", "*.pt"])):
        try:
            return discover_weight(sub, pat, what="%s 权重" % class_type)
        except Exception:
            continue
    return None


def render_plan_from_analysis(analysis, template_name="自定义工作流"):
    """把识别结果整理成前台可视化用的 render_plan（模板/模型/节点/参数）。"""
    params = analysis.get("params", {})
    nodes = []
    ml = analysis.get("model_loader")
    if ml:
        nodes.append({"role": "model_loader", "class_type": ml.get("class_type"),
                      "type": ml.get("type")})
    for l in analysis.get("loras", []):
        nodes.append({"role": "lora", "class_type": l.get("class_type")})
    if analysis.get("sampler"):
        nodes.append({"role": "sampler", "class_type": (analysis["sampler"] and analysis.get("params", {}).get("sampler", {}) or {}).get("class_type")})
    if analysis.get("latent"):
        nodes.append({"role": "latent", "class_type": analysis["latent"].get("mode")})
    plan = {
        "template_name": template_name,
        "mode": (analysis.get("latent") or {}).get("mode") or "unknown",
        "model": params.get("model"),
        "sampler": params.get("sampler"),
        "positive": params.get("positive"),
        "negative": params.get("negative"),
        "size": params.get("size"),
        "loras": params.get("loras"),
        "nodes": nodes,
    }
    return plan


def find_broken_links(wf):
    """扫描工作流缺失的关键连线，返回 [{node, class_type, input_name}]。

    兼容铁律：用户从 ComfyUI 导出的工作流可能存在漏连线（如 VAEDecode 未接
    samples），ComfyUI 会直接 400 拒绝。这里先识别，再由 repair_broken_links
    自动补连，保证导入的工作流可被正常使用。
    """
    missing = []
    for nid, node in (wf or {}).items():
        ct = (node or {}).get("class_type")
        req = _REQUIRED_LINK_INPUTS.get(ct)
        if not req:
            continue
        ins = (node or {}).get("inputs") or {}
        for name in req:
            link = ins.get(name)
            if not (isinstance(link, list) and len(link) >= 1 and link[0] in (wf or {})):
                missing.append({"node": nid, "class_type": ct, "input_name": name})
    return missing


def _find_producer(wf, exclude, prefer_related_to=None, **class_match):
    """在 wf 中找一个满足 class_type 条件的输出节点（排除 exclude 自身）。"""
    for nid, node in (wf or {}).items():
        if nid == exclude:
            continue
        ct = (node or {}).get("class_type")
        if ct in class_match.get("in_classes", ()):
            return nid
    return None


def repair_broken_links(wf, analysis=None):
    """自动补齐缺失的关键连线（只补缺失，不改已有连线），返回补连数。

    规则：
      - VAEDecode.samples ← 采样器输出（KSampler 类）
      - SaveImage/PreviewImage.images ← VAEDecode 输出
      - KSampler.latent_image ← EmptyLatentImage（T2I 断链兑底）
    """
    fixed = 0
    analysis = analysis or analyze_workflow(wf)
    for miss in find_broken_links(wf):
        nid, name = miss["node"], miss["input_name"]
        node = wf[nid]
        node.setdefault("inputs", {})
        if miss["class_type"] == "VAEDecode" and name == "samples" and analysis.get("sampler"):
            node["inputs"]["samples"] = [analysis["sampler"], 0]
            fixed += 1
        elif miss["class_type"] in ("SaveImage", "PreviewImage") and name == "images":
            vae = _find_producer(wf, nid, in_classes=("VAEDecode",))
            if vae:
                node["inputs"]["images"] = [vae, 0]
                fixed += 1
        elif name == "latent_image":
            lat = analysis.get("latent")
            if lat and lat.get("mode") == "t2i":
                node["inputs"]["latent_image"] = [lat["node"], 0]
                fixed += 1
    return fixed


def apply_intent(wf, intent, analysis, template_name="自定义工作流"):
    """把意图(提示词/种子/尺寸/LoRA/初始图)注入到识别出的节点，返回 (适配后工作流, render_plan)。

    intent 字段：
      prompt, negative, seed, steps, cfg, denoise, width, height,
      model(可选，强制底模名), loras([{name, strength_model?, strength_clip?}]),
      init_image(可选，本地初始图路径，仅 I2I 用；上传与 set 由 run_adapted_workflow 完成)
    注入规则：
      - 底模名仅在留空/<AUTO> 时自动兜底（checkpoint→设置底模；unet→扫描 unet 目录），否则保留工作流自带；
      - LoRA 节点按出现顺序与 intent.loras 一一对应注入；intent 不足则保留工作流自带 LoRA；
      - I2I 工作流必须提供 init_image，否则诚实抛错（不静默降级）。
    """
    wf = copy.deepcopy(wf)
    # 兼容铁律：先补断链（如 VAEDecode 缺 samples），再注入意图参数，
    # 保证导入的工作流能通过 ComfyUI 校验并正常出图
    repair_broken_links(wf, analysis)
    nodes = wf
    intent = intent or {}

    # 底模加载器
    if analysis.get("model_loader"):
        ml = analysis["model_loader"]
        node = nodes[ml["node"]]
        key = ml["name_key"]
        cur = (node.get("inputs") or {}).get(key)
        if intent.get("model"):
            node["inputs"][key] = intent["model"]
        elif cur in _AUTO_TOKENS:
            if ml["type"] == "checkpoint":
                from ai_local import _get_comfy_checkpoint
                node["inputs"][key] = _get_comfy_checkpoint()
            elif ml["type"] == "unet":
                node["inputs"][key] = _default_unet_name()
            else:
                node["inputs"][key] = _default_unknown_name(ml["class_type"])

    # 正/负向提示词
    if intent.get("prompt") is not None and analysis.get("positive"):
        nodes[analysis["positive"]["node"]]["inputs"]["text"] = intent["prompt"]
    if intent.get("negative") is not None and analysis.get("negative"):
        nodes[analysis["negative"]["node"]]["inputs"]["text"] = intent["negative"]

    # 采样器参数
    if analysis.get("sampler"):
        sin = nodes[analysis["sampler"]]["inputs"]
        if intent.get("seed") is not None:
            sin["seed"] = intent["seed"]
        if intent.get("steps") is not None:
            sin["steps"] = intent["steps"]
        if intent.get("cfg") is not None:
            sin["cfg"] = intent["cfg"]
        if intent.get("denoise") is not None:
            sin["denoise"] = intent["denoise"]

    # 潜在空间：T2I 设尺寸；I2I 必须给初始图
    lat = analysis.get("latent")
    if lat:
        if lat["mode"] == "t2i":
            li = nodes[lat["node"]]["inputs"]
            if intent.get("width"):
                li["width"] = intent["width"]
            if intent.get("height"):
                li["height"] = intent["height"]
        elif lat["mode"] == "i2i":
            if not intent.get("init_image"):
                raise RuntimeError(
                    "该参考图工作流为图生图(I2I)模式，需要提供初始参考图(init_image)。\n"
                    "「一键生成参考图集」为文生图模式：请改用文生图工作流，"
                    "或在角色卡提供初始图后再生成。")

    # LoRA：按序对应注入
    intent_loras = intent.get("loras") or []
    for i, l in enumerate(analysis.get("loras", [])):
        if i >= len(intent_loras):
            break
        spec = intent_loras[i] or {}
        node = nodes[l["node"]]["inputs"]
        node["lora_name"] = spec.get("name")
        if spec.get("strength_model") is not None:
            node["strength_model"] = spec["strength_model"]
        if spec.get("strength_clip") is not None:
            node["strength_clip"] = spec["strength_clip"]

    plan = render_plan_from_analysis(analyze_workflow(wf), template_name)
    return wf, plan


def run_adapted_workflow(wf, output_dir, timeout=600, init_image_path=None, emitter=None, label="生成参考图"):
    """提交适配后的工作流到 ComfyUI 并返回本地图像路径。

    - init_image_path：I2I 时先把本地图上传到 ComfyUI，再把文件名写回 LoadImage 节点；
    - emitter：可选，用于真实进度（提交/取回）；本函数不伪造步骤级进度。
    """
    if emitter is not None:
        emitter.step(None, label + " · 提交 ComfyUI", model="ComfyUI", progress=0.2)
    # I2I：上传初始图并写回节点
    if init_image_path and os.path.isfile(init_image_path):
        from layer0.comfyui_service import ComfyUIService
        svc = ComfyUIService()
        comfy_name = svc.upload_image(init_image_path)
        nodes = wf
        # 找到 LoadImage 节点写回（与 analyze 的 latent.node 一致）
        for nid, node in nodes.items():
            if (node or {}).get("class_type") == "LoadImage":
                (node.setdefault("inputs", {}))["image"] = comfy_name
                break
    from layer0.comfyui_service import ComfyUIService
    svc = ComfyUIService()
    # 兼容铁律：无 SaveImage 的工作流（如只有 PreviewImage）自动补挂 SaveImage，
    # 并移除等价的 PreviewImage，保证图像落 ComfyUI output 目录且取回唯一稳定
    vae = next((nid for nid, n in wf.items()
                if (n or {}).get("class_type") == "VAEDecode"), None)
    if vae:
        if not any((n or {}).get("class_type") == "SaveImage" for n in wf.values()):
            wf["77"] = {"class_type": "SaveImage", "inputs": {
                "images": [vae, 0], "filename_prefix": "manju_ref"}}
        for nid in list(wf.keys()):
            n = wf[nid]
            if (n or {}).get("class_type") == "PreviewImage" \
                    and ((n.get("inputs") or {}).get("images") or [None])[0] == vae:
                del wf[nid]

    def _wait_progress(elapsed_sec, note):
        # 等待期实时进度：只要 ComfyUI 还在执行就不做超时截断，前台持续可见已等待时长
        if emitter is not None:
            emitter.step_by_name(
                label + " · 提交 ComfyUI",
                log="%s · ComfyUI %s · 已等待 %ds（执行中不超时）" % (label, note, elapsed_sec),
                progress=min(0.2 + elapsed_sec / 600.0, 0.9))

    local = svc.generate(wf, output_dir, timeout=timeout,
                         on_progress=_wait_progress if emitter is not None else None)
    if emitter is not None:
        emitter.step(None, label + " · 取回图像", model="ComfyUI", progress=1.0)
    return local


def get_reference_workflow():
    """读取当前选定的参考图工作流（设置项 reference.workflow）。

    存储形态：
      {"source":"builtin"}                         → 内置 SD1.5
      {"source":"template","template_id":"xxx"}    → 已导入模板（需带 raw 才可用，否则回退内置）
      {"source":"custom","raw":{...}}              → 用户粘贴的 API 格式工作流
    缺失或解析失败 → 内置默认。
    """
    try:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT value FROM settings WHERE key=?", ("reference.workflow",))
        finally:
            conn.close()
    except Exception:
        row = None
    if not row:
        return DEFAULT_REFERENCE_WORKFLOW
    data = _parse_setting_value(row["value"])
    if not isinstance(data, dict):
        return DEFAULT_REFERENCE_WORKFLOW
    src = data.get("source")
    if src == "builtin" or src is None:
        return DEFAULT_REFERENCE_WORKFLOW
    if src == "custom" and isinstance(data.get("raw"), dict):
        return data["raw"]
    if src == "template" and data.get("template_id"):
        raw = load_user_template_raw(data["template_id"])
        if raw:
            return raw
    return DEFAULT_REFERENCE_WORKFLOW


def get_reference_workflow_name():
    """当前选定参考图工作流的展示名（内置/模板 ID/自定义，供 render_plan 前台可视化）。"""
    try:
        conn = get_conn()
        try:
            row = fetch_one(conn, "SELECT value FROM settings WHERE key=?", ("reference.workflow",))
        finally:
            conn.close()
    except Exception:
        row = None
    data = _parse_setting_value(row["value"]) if row else None
    if isinstance(data, dict):
        src = data.get("source")
        if src == "template" and data.get("template_id"):
            return str(data["template_id"])
        if src == "custom":
            return "自定义工作流"
    return "内置 SD1.5 文生图"


def load_user_template_raw(template_id):
    """从已导入模板(user_custom)读取原始工作流 JSON（若存在）。"""
    try:
        from features import user_templates
        return user_templates.get_user_template_raw(template_id)
    except Exception:
        return None


def analyze_reference_workflow(wf=None, template_name=None):
    """对给定(或当前选定)工作流做识别，返回 render_plan（供前台预览/可视化）。"""
    if wf is None:
        wf = get_reference_workflow()
    if not template_name:
        template_name = get_reference_workflow_name()
    return render_plan_from_analysis(analyze_workflow(wf), template_name)
