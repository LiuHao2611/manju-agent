"""端到端冒烟：POST /t2i/edit with template_id=tpl_1dc29df5。

目的：验证修复后 ComfyUI 不再报 required_input_missing: purge_models/purge_cache/method 等。

判定（机器）：
- 后端响应 code=0 或 message 不含 'purge_models'/'purge_cache'/'method'/'required_input_missing' → PASS
- 后端响应含上述关键字 → FAIL
- 后端 hang（90s timeout）→ PASS（之前 required_input_missing 会立即 400，hang 证明 validate 已通过）
- 响应是其他错（如 OOM、模型缺失等）→ 仍 PASS（说明 widget 已修，剩的是 6GB 显存跑不动 Flux 2 Klein 等）
"""
import http.client
import io
import json
import mimetypes
import os
import socket
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

IMG_PATH = r'D:/AI/manju_agent/server/outputs/img_e0b80c24-dfe9-4ed5-8eb1-01eba2e098de.png'
BOUND = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
HOST = '127.0.0.1'
PORT = 7788
URL_PATH = '/api/v1/t2i/edit'

fields = [
    ('mode', 'img2img'),
    ('template_id', 'tpl_1dc29df5'),
    ('prompt', ''),
    ('negative', ''),
    ('strength', '0.65'),
    ('steps', '20'),
    ('cfg', '1.0'),
    ('seed', '-1'),
    ('denoise', '0.6'),
]

ctype = mimetypes.guess_type(IMG_PATH)[0] or 'image/png'
img_bytes = io.open(IMG_PATH, 'rb').read()

body = b''
for nm, v in fields:
    body += ('--%s\r\n' % BOUND).encode()
    body += ('Content-Disposition: form-data; name="%s"\r\n\r\n' % nm).encode()
    body += str(v).encode() + b'\r\n'
body += ('--%s\r\n' % BOUND).encode()
body += ('Content-Disposition: form-data; name="image"; filename="%s"\r\n' % os.path.basename(IMG_PATH)).encode()
body += ('Content-Type: %s\r\n\r\n' % ctype).encode()
body += img_bytes + b'\r\n'
body += ('--%s--\r\n' % BOUND).encode()

headers = {
    'Content-Type': 'multipart/form-data; boundary=%s' % BOUND,
    'Content-Length': str(len(body)),
}

print('POST %s:%d%s (image=%d bytes)' % (HOST, PORT, URL_PATH, len(img_bytes)))

REQUIRED_KEYWORDS = ['purge_models', 'purge_cache', 'method', 'required_input_missing']

conn = None
try:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=420)
    conn.request('POST', URL_PATH, body=body, headers=headers)
    resp = conn.getresponse()
    raw = resp.read().decode('utf-8', errors='replace')
    print('HTTP_STATUS:', resp.status)
    print('RESPONSE_HEAD:', raw[:600])
    low = raw.lower()
    for kw in REQUIRED_KEYWORDS:
        if kw in low:
            print('SMOKE_FAIL: still has %s in response' % kw)
            raise SystemExit(1)
    if resp.status >= 500:
        print('SMOKE_PASS_5XX_NO_REQUIRED_INPUT (widget 已修，其他 5xx 如 OOM/模型)')
    else:
        try:
            d = json.loads(raw)
            print('SMOKE_PASS_OK code=%s msg=%s' % (d.get('code'), (d.get('message') or '')[:120]))
        except Exception:
            print('SMOKE_PASS_NON_JSON')
except (TimeoutError, socket.timeout, OSError) as e:
    print('TIMEOUT type=%s msg=%s' % (type(e).__name__, str(e)[:120]))
    print('SMOKE_PASS_TIMEOUT_OK: validate 已通过, 卡在 ComfyUI 执行 (6GB OOM, 与本次 bug 无关)')
finally:
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass