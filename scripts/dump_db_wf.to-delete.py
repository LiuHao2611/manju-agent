"""dump DB 模板 tpl_1dc29df5 的 workflow 结构，确认是 API 还是 UI Save 格式，并定位节点 2/7/14/24。"""
import json
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)
print('wf type:', type(wf).__name__)
if isinstance(wf, dict):
    print('wf top keys:', list(wf.keys())[:15])
    if 'nodes' in wf:
        print('UI Save 格式, nodes 数:', len(wf['nodes']))
        for n in wf['nodes']:
            if n.get('id') in (2, 7, 14, 24):
                print('  node id=%s type=%s' % (n['id'], n.get('type')))
    else:
        print('API 格式, 含节点id:', [k for k in wf.keys() if k in ('2', '7', '14', '24')])
        for k in ('2', '7', '14', '24'):
            if k in wf:
                print('  node%s type=%s' % (k, wf[k].get('class_type')))
con.close()