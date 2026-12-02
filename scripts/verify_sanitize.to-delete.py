"""用 DB 里真实的 tpl_1dc29df5 验证净化效果：打印纠正前后对比。"""
import json
import sqlite3
import sys

sys.path.insert(0, r'D:/AI/manju_agent/server')
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import ai_local  # noqa: E402

con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
con.close()

tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)

import copy
before = copy.deepcopy(wf)
after, fixed = ai_local._sanitize_comfy_inputs(copy.deepcopy(wf))

print('SANITIZE_FIXED_COUNT=%d' % len(fixed))
print('--- 纠正明细 (from -> to) ---')
for f in fixed:
    print('  node %-3s %-38s %-22s %r -> %r' % (
        f['node'], f['class_type'][:38], f['input'], f['from'], f['to']))

print()
print('--- 节点 5 (UltimateSDUpscale) 关键参数对比 ---')
b5 = before['5']['inputs']
a5 = after['5']['inputs']
keys = ['mask_blur', 'tile_padding', 'seam_fix_denoise', 'seam_fix_mode',
        'mode_type', 'sampler_name', 'scheduler', 'force_uniform_tiles',
        'tiled_decode', 'steps', 'cfg', 'denoise', 'seam_fix_width']
for k in keys:
    flag = '  <== 已纠正' if b5.get(k) != a5.get(k) else ''
    print('  %-22s %-14r -> %-14r%s' % (k, b5.get(k), a5.get(k), flag))

# link 完整性校验：所有 link 引用必须还在
import re
def links_of(inp):
    return {v[0] for v in inp.values() if isinstance(v, list) and len(v) >= 1}
all_ids = set(after.keys())
broken = []
for nid, n in after.items():
    if not isinstance(n, dict):
        continue
    for src in links_of(n.get('inputs') or {}):
        if str(src) not in all_ids:
            broken.append((nid, src))
print()
print('BROKEN_LINKS=%d %s' % (len(broken), broken[:5]))
print('SANITIZE_VERIFY_OK' if not broken else 'SANITIZE_VERIFY_LINK_BROKEN')