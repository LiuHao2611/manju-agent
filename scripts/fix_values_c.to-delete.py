"""修复 DB 模板 tpl_1dc29df5 里 ComfyMathExpression(13/20) 的 values.c 断联。
（DB 写回与 ZIT 副本生成分离，避免连接提前关闭。）"""
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# ---------- 1. 修复并写回 DB 模板 ----------
con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)

edge_node = None
for nid, n in wf.items():
    if not isinstance(n, dict):
        continue
    if n.get('class_type') != 'PrimitiveFloat':
        continue
    title = (n.get('_meta') or {}).get('title') or n.get('title') or ''
    if '边分块数' in title:
        edge_node = nid
        break
print('DB 模板边分块数节点 id =', edge_node)
assert edge_node is not None, '未找到边分块数节点'

for nid in ('13', '20'):
    n = wf.get(nid)
    old = n['inputs'].get('values.c')
    n['inputs']['values.c'] = [edge_node, 0]
    print('  节点%s values.c: %r -> %r' % (nid, old, n['inputs']['values.c']))

t['workflow'] = json.dumps(wf, ensure_ascii=False)
cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
            (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('DB_UPDATED tpl_1dc29df5 values.c -> 节点%s' % edge_node)

# ---------- 2. 生成修复后的 ZIT 副本（UI Save 格式，补 link）----------
BASE = r'D:/AI/json'
SUB = [d for d in os.listdir(BASE) if '宗师' in d][0]
DIR_ = os.path.join(BASE, SUB)
zpath = os.path.join(DIR_, [f for f in os.listdir(DIR_) if f == '高清放大ZIT.json'][0])
zit = json.load(open(zpath, encoding='utf-8'))
z_nodes = {str(n['id']): n for n in zit['nodes'] if n.get('id') is not None}
z_links = zit.get('links') or []
z_edge = None
for nid, n in z_nodes.items():
    if n.get('type') == 'PrimitiveFloat' and '边分块数' in (n.get('title') or ''):
        z_edge = nid
        break
print()
print('ZIT 边分块数节点 id =', z_edge)
if z_edge is not None:
    for nid in ('13', '20'):
        n = z_nodes[nid]
        idx = None
        for i, inp in enumerate(n.get('inputs') or []):
            if isinstance(inp, dict) and inp.get('name') == 'values.c':
                idx = i
                break
        if idx is None:
            print('  ZIT 节点%s 无 values.c 输入槽，跳过' % nid)
            continue
        new_link_id = max([l[0] for l in z_links if isinstance(l, list) and l] + [0]) + 1
        z_links.append([new_link_id, int(z_edge), 0, int(nid), idx, 'FLOAT'])
        n['inputs'][idx]['link'] = new_link_id
        print('  ZIT 节点%s values.c 连到节点%s (新 link id=%s)' % (nid, z_edge, new_link_id))
    zit['links'] = z_links
    out = os.path.join(DIR_, '高清放大ZIT_修复.json')
    json.dump(zit, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('ZIT 修复副本已生成:', out)
else:
    print('!! ZIT 未找到边分块数节点')
