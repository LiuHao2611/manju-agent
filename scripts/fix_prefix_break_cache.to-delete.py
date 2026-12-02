"""临时：给 DB 模板 tpl_1dc29df5 的 SaveImage(节点14) filename_prefix 加随机后缀，
绕过 ComfyUI 节点缓存（无需重启后端），验证修复后工作流是否真正执行并出图。"""
import json
import random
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
n14['inputs']['filename_prefix'] = (old or 'perfect') + '_r%d' % random.randint(100000, 999999)
t['workflow'] = json.dumps(wf, ensure_ascii=False)
cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
            (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('node14 filename_prefix: %r -> %r' % (old, n14['inputs']['filename_prefix']))
print('DB_UPDATED (临时破缓存，验证后可恢复前缀)')