import json
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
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

TARGET = '21'
print('--- 节点 %s 自身 (%s) ---' % (TARGET, wf.get(TARGET, {}).get('class_type')))
print('  inputs:', json.dumps(wf.get(TARGET, {}).get('inputs', {}), ensure_ascii=False))

print()
print('--- 谁引用了节点 %s 的输出（下游）---' % TARGET)
found = False
for nid, n in wf.items():
    if not isinstance(n, dict):
        continue
    for k, v in (n.get('inputs') or {}).items():
        if isinstance(v, list) and len(v) >= 1 and str(v[0]) == TARGET:
            print('  节点 %-3s (%s) 的 %s = %s' % (nid, n.get('class_type'), k, v))
            found = True
if not found:
    print('  <无人引用 —— 节点 %s 是终端/孤立节点>' % TARGET)

print()
print('--- 节点 5 (UltimateSDUpscale) 的输入来源 ---')
for k, v in (wf.get('5', {}).get('inputs') or {}).items():
    if isinstance(v, list):
        src = str(v[0])
        src_type = (wf.get(src) or {}).get('class_type')
        print('  %-16s <- 节点 %-3s (%s)' % (k, src, src_type))

print()
print('--- 节点 11 (PurgeVRAM) / 14 (SaveImage) / 12 (ColorAdapter) 上游 ---')
for nid in ('11', '14', '12'):
    n = wf.get(nid) or {}
    print('  节点 %s (%s):' % (nid, n.get('class_type')))
    for k, v in (n.get('inputs') or {}).items():
        if isinstance(v, list):
            print('     %-16s <- 节点 %-3s (%s)' % (k, str(v[0]), (wf.get(str(v[0])) or {}).get('class_type')))
        else:
            print('     %-16s = %r' % (k, v))