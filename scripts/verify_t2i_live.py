# -*- coding: utf-8 -*-
"""文生图模板化「真实出图」冒烟验证（机器判定）。

流程：POST /t2i/generate(模板) -> 轮询 /t2i/tasks/{id} -> 断言成功且有真实图片。
同时验证：导入一个自定义工作流模板 -> 用其生成 -> 断言成功且 model 标注 custom。
"""
import sys, time, json, urllib.request, urllib.error

BASE = "http://127.0.0.1:7788/api/v1"


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())


def poll(task_id, timeout=420):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = get("/t2i/tasks/%s" % task_id)
        task = d.get("data", {}).get("task", {})
        st = task.get("status")
        if st in ("succeeded", "failed", "canceled"):
            return {"status": st,
                    "result": task.get("result"),
                    "error_message": task.get("error_message")}
        time.sleep(5)
    raise RuntimeError("轮询超时未结束: %s" % task_id)


def assert_eq(name, got, exp):
    if got != exp:
        print("FAIL %s: got=%r exp=%r" % (name, got, exp))
        sys.exit(1)
    print("PASS %s = %r" % (name, got))


# 1) 多风格模板：动漫插画（内置 preset，验证模板驱动的真实出图）
r = post("/t2i/generate", {"prompt": "一只戴草帽的猫，阳光下的花园", "negative": "",
                           "resolution": "832", "ratio": "9:16", "style": "动漫",
                           "steps": 20, "count": 1, "seed": 123, "enhance": False,
                           "orchestrator": "none", "template_id": "builtin_anime"})
assert "task_id" in r.get("data", {}), "未返回 task_id: %r" % r
tid = r["data"]["task_id"]
print("generate task_id =", tid)
res = poll(tid)
assert_eq("live.anime.status", res.get("status"), "succeeded")
imgs = (res.get("result") or {}).get("images") or []
if not imgs:
    print("FAIL live.anime: 无图片, note=", res.get("error_message"))
    sys.exit(1)
print("PASS live.anime.images = %d, model=%s" % (len(imgs), (res.get("result") or {}).get("model")))
print("     first_image = %s" % imgs[0].get("url"))

# 2) 自定义工作流模板：导入一个极简可运行工作流（占位符 {{prompt}}/{{negative}}/{{seed}}/{{width}}/{{height}}/{{steps}}/{{cfg}}/{{sampler}}/{{scheduler}}/{{denoise}}/{{checkpoint}}）
wf = {
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{checkpoint}}"}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": "{{width}}", "height": "{{height}}", "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}", "clip": ["4", 1]}},
    "3": {"class_type": "KSampler", "inputs": {"seed": "{{seed}}", "steps": "{{steps}}", "cfg": "{{cfg}}",
          "sampler_name": "{{sampler}}", "scheduler": "{{scheduler}}", "denoise": "{{denoise}}",
          "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "manju_custom"}},
}
ct = post("/t2i/templates", {"name": "冒烟自定义", "category": "测试", "mode": "custom",
                             "workflow": wf, "negative": "", "style_suffix": "",
                             "width": 512, "height": 512, "steps": 18, "cfg": 7,
                             "sampler": "euler", "scheduler": "normal", "denoise": 1, "checkpoint": ""})
cid = ct.get("data", {}).get("template", {}).get("id")
assert cid, "自定义模板未创建: %r" % ct
print("custom template created id =", cid)

r2 = post("/t2i/generate", {"prompt": "霓虹都市夜景", "negative": "", "resolution": "512", "ratio": "1:1",
                            "style": "写实", "steps": 18, "count": 1, "seed": 9, "enhance": False,
                            "orchestrator": "none", "template_id": cid})
tid2 = r2["data"]["task_id"]
res2 = poll(tid2)
assert_eq("live.custom.status", res2.get("status"), "succeeded")
imgs2 = (res2.get("result") or {}).get("images") or []
if not imgs2:
    print("FAIL live.custom: 无图片, note=", res2.get("error_message"))
    sys.exit(1)
assert_eq("live.custom.model", (res2.get("result") or {}).get("model"), "custom(冒烟自定义)")
print("PASS live.custom.images = %d" % len(imgs2))

# 清理：删除冒烟自定义模板
dd = post("/t2i/templates", {"id": cid})
print("cleanup deleted =", dd.get("data", {}).get("deleted"))

print("\nALL T2I LIVE TESTS PASSED")
