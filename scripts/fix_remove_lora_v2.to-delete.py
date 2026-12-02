"""删节点 7 (LoraLoaderModelOnly flux-2-klein-NSFW 缺失) → 节点2 model 改连 节点24 (UNETLoader F2K-9b-moodyDesireMix 存在)，
并破缓存。兼容 inputs 为 list 或 dict 两种格式。"""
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


def find_input(node, name):
    ins = node.get('inputs')
    if isinstance(ins, dict):
        return ins.get(name)
    if isinstance(ins, list):
        return next((i for i in ins if i.get('name') == name), None)
    return None


def set_link(node, name, link):
    it = find_input(node, name)
    if isinstance(it, dict):
        it['link'] = link
        return True
    return False


n24 = wf.get('24')
print('节点24 unet_name=', find_input(n24, 'unet_name') if n24 else None)

n2 = wf['2']
print('节点2 model 旧=', find_input(n2, 'model'))
set_link(n2, 'model', [24, 0])
print('节点2 model 改 -> [24,0]')

if '7' in wf:
    del wf['7']
    print('已删节点7 (LoraLoaderModelOnly flux-2-klein-NSFW)')

if isinstance(wf.get('links'), list):
    wf['links'] = [l for l in wf['links'] if not (isinstance(l, list) and len(l) >= 4 and (l[1] == 7 or l[3] == 7))]

n14 = wf.get('14')
if n14:
    fp_it = find_input(n14, 'filename_prefix')
    if isinstance(fp_it, dict) and isinstance(fp_it.get('value'), str):
        fp_it['value'] = fp_it['value'] + '_r%d' % random.randint(100000, 999999)
        print('节点14 prefix 破缓存:', fp_it['value'])
    elif isinstance(fp_it, str):
        n14['inputs']['filename_prefix'] = fp_it + '_r%d' % random.randint(100000, 999999)
        print('节点14 prefix 破缓存:', n14['inputs']['filename_prefix'])

t['workflow'] = json.dumps(wf, ensure_ascii=False)
cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
            (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('DB_UPDATED')