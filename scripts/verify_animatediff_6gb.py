# -*- coding: utf-8 -*-
"""最小验证：在 GTX 1660 Ti 6GB + fp32 ComfyUI 上跑一次真实 AnimateDiff 文生视频，
确认能否产出真正运动的视频（非 PPT 幻灯片）。跑完用帧差判定运动。"""
import urllib.request, json, time, sys, os, subprocess, glob

COMFY = "http://127.0.0.1:8188"
TEMPLATE = r"d:/AI/manju_agent/server/intent_engine/templates/shot_video_gen_animatediff.json"
OUT_DIR = r"d:/AI/manju_agent/_verify_out"
os.makedirs(OUT_DIR, exist_ok=True)

FILLS = {
    "ckpt_name": "v1-5-pruned-emaonly.safetensors",
    "motion_module": "mm_sd_v15_v2.ckpt",
    "positive_prompt": "A young woman with flowing hair walks through a sunny field, wind blows her dress, cinematic, smooth motion",
    "negative_prompt": "low quality, blurry, watermark, text, distorted, jittery, oversaturated",
    "width": 512, "height": 512, "num_frames": 16, "seed": 1234567, "steps": 20, "cfg": 7.5,
}


def post(path, data):
    req = urllib.request.Request(COMFY + path, data=json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def fill(wf, fills):
    s = json.dumps(wf)
    for k, v in fills.items():
        s = s.replace("{{%s}}" % k, str(v))
    return json.loads(s)


def analyze(path):
    fdir = os.path.join(OUT_DIR, "frames")
    os.makedirs(fdir, exist_ok=True)
    for f in glob.glob(os.path.join(fdir, "f*.png")):
        os.remove(f)
    subprocess.run(["ffmpeg", "-y", "-i", path, os.path.join(fdir, "f%03d.png")],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    files = sorted(glob.glob(os.path.join(fdir, "f*.png")))
    print("  抽帧数:", len(files))
    if len(files) < 2:
        print("  [FAIL] 帧数<2，不是视频")
        return
    try:
        import numpy as np
        from PIL import Image
        diffs, means, prev = [], [], None
        for fp in files:
            im = np.asarray(Image.open(fp).convert("L"), dtype=np.float32)
            if prev is not None:
                diffs.append(np.mean(np.abs(im - prev)) / 255.0)
            means.append(im.mean())
            prev = im
        avg = sum(diffs) / len(diffs)
        mx = max(diffs)
        bright = sum(means) / len(means)
        print("  平均帧差=%.4f 最大帧差=%.4f 平均亮度=%.1f" % (avg, mx, bright))
        if avg <= 0.02:
            print("  [结论] 帧差≈0，仍是静态/接近PPT（未产生真实运动）")
        elif bright < 8:
            print("  [结论] 画面接近全黑（fp16黑屏类问题）")
        else:
            print("  [结论] 是真实运动视频（帧差>0.02，非PPT）")
    except ImportError:
        print("  无 numpy/PIL，仅报告帧数")


def main():
    with open(TEMPLATE, encoding="utf-8") as f:
        wf = json.load(f)["prompt"]
    wf = fill(wf, FILLS)
    print("[1/3] 提交 AnimateDiff 工作流 (512x512, 16帧, fp32) ...")
    resp = post("/prompt", {"prompt": wf, "client_id": "verify6gb"})
    pid = resp["prompt_id"]
    with open(os.path.join(OUT_DIR, "prompt_id.txt"), "w") as _f:
        _f.write(pid)
    print("  prompt_id =", pid)

    print("[2/3] 轮询结果 (最长30分钟) ...")
    deadline = time.time() + 30 * 60
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(COMFY + "/history/" + pid, timeout=10) as r:
                hist = json.loads(r.read())
        except Exception:
            hist = {}
        if pid in hist:
            item = hist[pid]
            if "outputs" in item:
                vid = None
                for nid, o in item["outputs"].items():
                    if isinstance(o, dict):
                        for _k in ("videos", "gifs"):
                            if o.get(_k):
                                vid = o[_k][0]
                                break
                    if vid:
                        break
                if not vid:
                    print("[FAIL] 无视频输出，outputs=", item.get("outputs"))
                    sys.exit(2)
                url = "%s/view?filename=%s&subfolder=%s&type=%s" % (
                    COMFY, vid["filename"], vid.get("subfolder", ""), vid.get("type", "output"))
                data = urllib.request.urlopen(url, timeout=120).read()
                outp = os.path.join(OUT_DIR, "anim_6gb.mp4")
                with open(outp, "wb") as f:
                    f.write(data)
                print("[3/3] 视频已生成:", outp, "(%d bytes)" % len(data))
                analyze(outp)
                sys.exit(0)
            st = item.get("status", {})
            if st.get("status_str") == "error":
                print("[ERROR] ComfyUI 执行失败:", json.dumps(st, ensure_ascii=False)[:800])
                sys.exit(3)
        time.sleep(5)
    print("[TIMEOUT] 30分钟内未完成")
    sys.exit(4)


if __name__ == "__main__":
    main()
