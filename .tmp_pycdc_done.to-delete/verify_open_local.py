# -*- coding: utf-8 -*-
"""验证 /t2i/open-local 修复：ComfyUI output 目录能找到 + 信封规范。"""
import io, json, os, sys, urllib.request, urllib.error
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

def hit(name):
    req = urllib.request.Request(
        'http://127.0.0.1:7788/api/v1/t2i/open-local?name=' + urllib.request.quote(name))
    try:
        r = urllib.request.urlopen(req, timeout=5)
        return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')

cases = [
    # (filename, expected_kind)
    ('perfect%date:yyyyMMddhhmmss%_374412_00001_.png', 'real_comfy'),  # 真存在的ComfyUI output
    ('edit_842188ee8387.png', 'real_manju'),       # manju outputs
    ('definitely_does_not_exist_xyz.png', 'miss'),  # 不存在
    ('', 'empty'),                                   # 空名
]
for name, kind in cases:
    code, body = hit(name)
    try:
        j = json.loads(body)
        head = 'code=%s, msg=%s' % (j.get('code'), (j.get('message') or '')[:60])
    except Exception:
        head = body[:80]
    print('%-50s -> HTTP %s | %s' % ('name=' + repr(name)[:40], code, head))