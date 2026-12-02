"""删 DB 模板 tpl_1dc29df5 的节点 7 (LoraLoaderModelOnly flux-2-klein-NSFW，文件缺失导致 USUO 被剪枝)，
把节点 2 (ModelSamplingAuraFlow) 的 model 输入改连节点 24 (UNETLoader F2K-9b-moodyDesireMix，文件存在)，
并给 SaveImage(14) filename_prefix 加随机后缀破 ComfyUI 缓存。等价于整合版"LoRA 缺失静默跳过"的实际行为。"""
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


def nodes():
    return [k for k in wf if str(k).isdigit()]


print('删前节点数:', len(nodes()))
n24 = wf.get('24')
if n24:
    print('节点24 (UNETLoader) unet_name=%s' % n24['inputs'].get('unet_name'))

n2 = wf['2']
old_link = n2['inputs']['model']['link']
n2['inputs']['model']['link'] = [24, 0]
print('节点2 model link: %s -> [24,0]' % old_link)

if '7' in wf:
    del wf['7']
    print('已删节点7 (LoraLoaderModelOnly flux-2-klein-NSFW)')

# 破缓存
if 'links' in wf and isinstance(wf['links'], list):
    wf['links'] = [l for l in wf['links'] if not (isinstance(l, list) and len(l) >= 4 and (l[1] == 7 or l[3] == 7))]
n14 = wf.get('14')
if n14:
    fp = n14['inputs'].get('filename_prefix')
    if isinstance(fp, str):
        n14['inputs']['filename_prefix'] = fp + '_r%d' % random.randint(100000, 999999)
        print('节点14 prefix 破缓存:', n14['inputs']['filename_prefix'])

print('删后节点数:', len(nodes()))
t['workflow'] = json.dumps(wf, ensure_ascii=False)
cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
            (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('DB_UPDATED')