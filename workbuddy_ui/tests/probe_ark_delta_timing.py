# -*- coding: utf-8 -*-
"""探针：真实 ark Responses API 流式增量的「到达时刻」分布。

目的：判定「前端看不到逐字流式」是
  (A) ark 侧批量下发（增量集中在少数时间点爆发），还是
  (B) 服务端 SSE 长连接没有实时 flush。

用法：python tests/probe_ark_delta_timing.py [提示语]
输出：每个 SSE 事件的 相对秒数 / 类型 / delta 长度，以及按秒聚合的直方图。
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_cfg():
    p = os.path.join(ROOT, "stub_data", "ark_config.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    prompt = sys.argv[1] if len(sys.argv) > 1 else (
        "请认真思考后回答：一个本地离线版的 AI 对话前端，为什么用户看不到模型的思考过程？"
        "请给出 5 条可能原因并逐条分析。")
    cfg = load_cfg()
    body = {
        "model": cfg.get("model"),
        "stream": True,
        "input": [{"type": "message", "role": "user",
                   "content": [{"type": "input_text", "text": prompt}]}],
    }
    req = urllib.request.Request(
        cfg.get("endpoint") or "https://ark.cn-beijing.volces.com/api/v3/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + (cfg.get("api_key") or "").strip(),
                 "Content-Type": "application/json",
                 "Accept": "text/event-stream"},
        method="POST")

    t0 = time.time()
    rows = []
    n_reason = n_text = 0
    with urllib.request.urlopen(req, timeout=int(cfg.get("timeout") or 180)) as resp:
        print("HTTP", resp.status, resp.headers.get("Content-Type"),
              "| CE=", resp.headers.get("Content-Encoding"),
              "| TE=", resp.headers.get("Transfer-Encoding"),
              "| CL=", resp.headers.get("Content-Length"))
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            d = line[5:].strip()
            if not d or d == "[DONE]":
                print("%.2fs  [DONE]" % (time.time() - t0))
                break
            try:
                j = json.loads(d)
            except Exception:
                continue
            ty = j.get("type") or ""
            if ty == "response.reasoning_summary_text.delta":
                n_reason += 1
                rows.append((time.time() - t0, "R", len(j.get("delta") or "")))
            elif ty == "response.output_text.delta":
                n_text += 1
                rows.append((time.time() - t0, "T", len(j.get("delta") or "")))
            elif ty.endswith(".added") or ty.endswith(".done") or ty == "response.completed":
                rows.append((time.time() - t0, "·", 0))
                if ty == "response.completed":
                    break

    print("\n=== 增量到达明细（前 40 条）===")
    for r in rows[:40]:
        print("  %6.2fs  %s  len=%d" % r)
    print("\n=== 按秒聚合（每秒增量条数）===")
    hist = {}
    for t, k, n in rows:
        if k in ("R", "T"):
            hist.setdefault(int(t), []).append(k)
    for sec in sorted(hist):
        bar = "#" * len(hist[sec])
        print("  t=%3ds  n=%3d  %s" % (sec, len(hist[sec]), bar))
    print("\n总耗时 %.2fs | reasoning 增量 %d 条 | 正文增量 %d 条" % (
        time.time() - t0, n_reason, n_text))
    if rows:
        span = rows[-1][0] - rows[0][0]
        print("首条→末条跨度 %.2fs" % span)


if __name__ == "__main__":
    main()
