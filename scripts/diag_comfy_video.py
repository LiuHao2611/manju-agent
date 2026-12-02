# -*- coding: utf-8 -*-
"""诊断 _comfy_text2video 在 6GB 上的真实耗时与是否成功（独立调用，计时）。"""
import sys, time, traceback
sys.path.insert(0, r"D:\AI\manju_agent\server")
import ai_local

t0 = time.time()
print("[diag] CALL _comfy_text2video 512x512 16f timeout=1800", flush=True)
try:
    r = ai_local._comfy_text2video(
        "A young man walking into a cozy living room, daytime, cinematic lighting, photorealistic",
        width=512, height=512, num_frames=16, seed=999, timeout=1800)
    print("[diag] RESULT:", r, "cost=%.1fs" % (time.time() - t0), flush=True)
except Exception as e:
    print("[diag] EXC:", repr(e), "cost=%.1fs" % (time.time() - t0), flush=True)
    traceback.print_exc()
