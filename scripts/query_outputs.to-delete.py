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

print('--- 所有节点 class_type ---')
for nid in sorted(wf.keys(), key=lambda x: int(x) if x.isdigit() else 0):
    n = wf[nid]
    if isinstance(n, dict):
        print('  %-4s %s' % (nid, n.get('class_type')))

print()
print('--- 疑似输出节点 (11/14/16/25) 详情 ---')
for nid in ('11', '14', '16', '25'):
    n = wf.get(nid)
    if isinstance(n, dict):
        print('  node %s: %s' % (nid, n.get('class_type')))
        print('    inputs:', json.dumps(n.get('inputs', {}), ensure_ascii=False)[:250])