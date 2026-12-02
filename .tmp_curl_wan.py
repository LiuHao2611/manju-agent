# -*- coding: utf-8 -*-
"""严格按用户新给的 curl 复现：wan2-1-14b-i2v-250225 + i2v 图片。
payload 跟用户 curl 一字不差，不加任何额外字段。
"""
import json, sqlite3, time, urllib.request, urllib.error

DB = r"D:\AI\manju_agent\server\_work_snapshot.db"
c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
v = json.loads(c.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()['value'])

USER_KEY = "ark-e6c0198a-c70b-4033-b4a0-9e0a655affd6-60936"
DB_KEY = (v['video']['online'].get('apiKey') or '').strip()
print("DB key  : %s... (len=%d)" % (DB_KEY[:12], len(DB_KEY)))
print("用户贴的: %s... (len=%d)" % (USER_KEY[:12], len(USER_KEY)))
print("一致？  : %s" % (USER_KEY == DB_KEY))
KEY = USER_KEY

URL = "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks"

BODY = {
    "model": "wan2-1-14b-i2v-250225",
    "content": [
        {
            "type": "text",
            "text": "夏日海滩度假风格，一只戴墨镜的白猫坐在冲浪板上。这只毛发蓬松的猫咪放松地看着镜头，时不时地摇晃着脑袋；背景是模糊的海滩景致，包含清澈海水、远处青山，以及白云点缀的蓝天。猫咪摆出自然松弛的姿态，仿佛在享受海风与暖烘烘的阳光；用特写镜头突出猫咪的细腻细节，同时强化海边清爽的氛围。 --resolution 720p --duration 5 --watermark true"
        },
        {
            "type": "image_url",
            "image_url": {
                "url": "https://ark-project.tos-cn-beijing.volces.com/doc_image/wan_cat_i2v.jpeg"
            }
        }
    ]
}

print("=" * 78)
print("payload (跟用户 curl 一致):")
print(json.dumps(BODY, ensure_ascii=False, indent=2))
print("=" * 78)

t0 = time.time()
try:
    req = urllib.request.Request(
        URL, data=json.dumps(BODY).encode('utf-8'),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + KEY},
        method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode('utf-8')
    dt = time.time() - t0
    print("HTTP %s  (%.1fs)" % (r.status, dt))
    print("resp: %s" % raw[:800])
    try:
        tid = json.loads(raw).get('id', '')
        print(">>> 任务 id = %s" % tid)
        # 落盘，便于随后轮询
        with open(r"D:\AI\manju_agent\.tmp_last_tid.txt", "w", encoding="utf-8") as f:
            f.write(tid)
    except Exception:
        pass
except urllib.error.HTTPError as e:
    dt = time.time() - t0
    body_err = e.read().decode('utf-8', 'replace')
    print("HTTP %s  (%.1fs)" % (e.code, dt))
    try:
        ej = json.loads(body_err)
        print("code  : %s" % ej.get('error', {}).get('code'))
        print("message FULL: %s" % ej.get('error', {}).get('message'))
    except Exception:
        print("raw err: %s" % body_err[:800])
except Exception as e:
    print("EXC %s: %s" % (type(e).__name__, e))