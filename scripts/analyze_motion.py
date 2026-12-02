# -*- coding: utf-8 -*-
"""对已有 AnimateDiff 产物做运动检测：抽帧算相邻帧差 + 非黑判定。"""
import os, subprocess, glob
import numpy as np
from PIL import Image

path = r"D:\AI\manju_agent\_verify_segment.mp4"
fdir = r"d:/AI/manju_agent/_verify_out/frames"
os.makedirs(fdir, exist_ok=True)
for f in glob.glob(fdir + "/*.png"):
    os.remove(f)

rc = subprocess.run(["ffmpeg", "-y", "-i", path, os.path.join(fdir, "f%03d.png")],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("ffmpeg rc =", rc.returncode)

files = sorted(glob.glob(fdir + "/*.png"))
print("抽帧数:", len(files))
if len(files) < 2:
    print("[FAIL] 帧数<2")
    raise SystemExit(2)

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
# 切除镜头切换帧（帧差>0.1），只看镜头内部是否运动
inner = [d for d in diffs if d < 0.1]
inner_avg = (sum(inner) / len(inner)) if inner else 0.0
print("平均帧差=%.4f  最大帧差=%.4f  镜头内平均帧差=%.4f  平均亮度=%.1f" % (avg, mx, inner_avg, bright))
if bright < 8:
    print("结论: 黑屏（fp16 类问题）")
elif inner_avg <= 0.02:
    print("结论: 镜头内部静态（PPT类：仅镜头间切换，无真实运动）")
else:
    print("结论: 镜头内部有运动（真实视频，非PPT）")
