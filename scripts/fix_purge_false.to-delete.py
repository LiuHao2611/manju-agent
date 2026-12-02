"""把工作流里 purge_models / purge_cache 置为 false。

背景：这两个字段是 PurgeVRAM V2 的 required BOOLEAN（default=true）。用户导入的
工作流里原本缺失，按 default 补成 true 后会触发「清缓存 + 卸载模型」，导致下游
SaveImage 链路取不到图 → ComfyUI 报「执行完成但未产出图像文件」。

保守策略：这类「破坏性/副作用型」开关缺失时一律补 false（不改数据、不破坏链路），
用户确实需要清理显存时会在工作流里显式设 true。
"""
import json
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

DESTRUCTIVE = ('purge_models', 'purge_cache')

con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])

changed_ids = []
for t in tmpls:
    wf = t.get('workflow')
    if not wf:
        continue
    if isinstance(wf, str):
        wf = json.loads(wf)
    tpl_changed = False
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        inp = n.get('inputs')
        if not isinstance(inp, dict):
            continue
        for f in DESTRUCTIVE:
            if f in inp and inp[f] is not False:
                print('  [%s node %s (%s)] %s: %r -> False'
                      % (t.get('id'), nid, n.get('class_type'), f, inp[f]))
                inp[f] = False
                tpl_changed = True
    if tpl_changed:
        t['workflow'] = json.dumps(wf, ensure_ascii=False)
        changed_ids.append(t.get('id'))

if changed_ids:
    cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
                (json.dumps(data, ensure_ascii=False),))
    con.commit()
con.close()
print('DB_UPDATED:', changed_ids)