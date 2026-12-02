"""恢复 DB 模板 tpl_1dc29df5 的 SaveImage(节点14) filename_prefix 为原值（撤销临时破缓存改动）。"""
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
n14 = wf['14']
old = n14['inputs'].get('filename_prefix')
if isinstance(old, str) and old.endswith('_r' + old.split('_r')[-1]) if '_r' in old else False:
    n14['inputs']['filename_prefix'] = old.rsplit('_r', 1)[0]
    t['workflow'] = json.dumps(wf, ensure_ascii=False)
    cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
                (json.dumps(data, ensure_ascii=False),))
    con.commit()
print('node14 filename_prefix 恢复为:', n14['inputs'].get('filename_prefix'))
con.close()