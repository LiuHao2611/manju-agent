"""对比 整合版 与 ZIT 里所有「模型加载类」节点的参数（lora_name/clip_name/unet_name/
vae_name/model_name），找出 ZIT 复制到后参数是否与整合版一致 —— 这是「整合版能跑、ZIT 不能」的关键。"""
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = r'D:/AI/json'
SUB = [d for d in os.listdir(BASE) if '宗师' in d][0]
DIR_ = os.path.join(BASE, SUB)


def load(name):
    p = os.path.join(DIR_, [f for f in os.listdir(DIR_) if f == name][0])
    return json.load(open(p, encoding='utf-8'))


def name_params(w):
    res = []
    for n in (w.get('nodes') or []):
        ct = n.get('type')
        if not ct:
            continue
        if any(k in ct for k in ('Loader', 'LoraLoader', 'CLIPLoader', 'UNETLoader',
                                  'VAELoader', 'UpscaleModelLoader', 'ModelLoader')):
            inp = n.get('inputs') or {}
            keys = [k for k in ('lora_name', 'clip_name', 'unet_name', 'vae_name',
                                'model_name', 'ckpt_name') if k in inp]
            vals = {k: inp[k] for k in keys}
            res.append((n.get('id'), ct, n.get('title'), vals))
    return res


allw = load('整合版.json')
zit = load('高清放大ZIT.json')
a = name_params(allw)
z = name_params(zit)

print('=== 整合版 里加载类节点 (%d) ===' % len(a))
for nid, ct, title, vals in a:
    print('  节点%-5s %-30s title=%-14s %s' % (nid, ct, title, vals))
print()
print('=== ZIT 里加载类节点 (%d) ===' % len(z))
for nid, ct, title, vals in z:
    print('  节点%-4s %-30s title=%-14s %s' % (nid, ct, title, vals))
