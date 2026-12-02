"""确认 UNETLoader 能否扫到 F2K-9b-moodyDesireMix + 读 DB 模板节点 24 的 unet_name。"""
import json
import sqlite3
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 1) /object_info UNETLoader 选项
info = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/object_info/UNETLoader', timeout=20).read())
spec = (info.get('UNETLoader') or {}).get('input', {}).get('required', {})
for k, v in spec.items():
    if isinstance(v, list) and v and isinstance(v[0], list):
        names = v[0]
        hit = [n for n in names if 'F2K' in str(n) or 'moody' in str(n).lower() or 'Klein' in str(n)]
        print('UNETLoader %s: 选项数=%d, 含F2K=%s' % (k, len(names), hit))

# 2) DB 模板节点 24 unet_name
con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)
n24 = wf.get('24')
if n24:
    print('节点24 type=%s widgets_values=%s' % (n24.get('type'), n24.get('widgets_values')))
n2 = wf.get('2')
if n2:
    mins = {i['name']: i.get('link') for i in (n2.get('inputs') or [])}
    print('节点2 inputs(links)=%s' % mins)
n7 = wf.get('7')
if n7:
    print('节点7 type=%s widgets_values=%s' % (n7.get('type'), n7.get('widgets_values')))
con.close()