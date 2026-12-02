"""临时把 SaveImage(节点14) 的 images 从 PurgeVRAM(节点11) 改为直连 USUO(节点5)，
用于验证「PurgeVRAM V2 的 * 通配输出导致 ComfyUI 跳过整条保存链路」的假设。

用法：
  python verify_bypass_purge.to-delete.py on    切到直连
  python verify_bypass_purge.to-delete.py off   恢复为经过 PurgeVRAM
"""
import json
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

mode = sys.argv[1] if len(sys.argv) > 1 else 'on'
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
old = n14['inputs'].get('images')
if mode == 'on':
    n14['inputs']['images'] = ['5', 0]   # 直连 USUO，绕过 PurgeVRAM(11)
else:
    n14['inputs']['images'] = ['11', 0]  # 恢复：经过 PurgeVRAM
print('node14.images: %r -> %r (mode=%s)' % (old, n14['inputs']['images'], mode))

t['workflow'] = json.dumps(wf, ensure_ascii=False)
cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
            (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('DB_UPDATED')