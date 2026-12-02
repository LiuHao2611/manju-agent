"""UI Save 格式：模型名在 widgets_values 里。查整合版 / ZIT 里所有加载节点的 widgets_values，
定位高清放大组实际引用的模型，并对比两者是否一致。"""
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


def loaders_with_models(w):
    res = []
    for n in (w.get('nodes') or []):
        ct = n.get('type')
        if not ct:
            continue
        if any(k in ct for k in ('LoraLoader', 'CLIPLoader', 'UNETLoader', 'VAELoader',
                                  'UpscaleModelLoader', 'CheckpointLoaderSimple')):
            wv = n.get('widgets_values') or []
            model = wv[0] if wv else None
            res.append((n.get('id'), ct, model))
    return res


allw = load('整合版.json')
zit = load('高清放大ZIT.json')

print('=== ZIT 加载节点 widgets_values[0] ===')
for nid, ct, model in loaders_with_models(zit):
    print('  节点%-4s %-24s %s' % (nid, ct, model))

print()
print('=== 整合版 里引用了 flux-2-klein / qwen_3_8b / 4x-UltraSharp 的加载节点 ===')
hits = []
for nid, ct, model in loaders_with_models(allw):
    if model and any(x in str(model) for x in ('flux-2-klein', 'qwen_3_8b', '4x-UltraSharp', 'F2K')):
        hits.append((nid, ct, model))
        print('  节点%-5s %-24s %s' % (nid, ct, model))
if not hits:
    print('  (整合版里没有任何节点引用这些模型名)')
    # 列出整合版里所有 LoraLoaderModelOnly / CLIPLoader 的模型，方便看用户实际用的
    print('  整合版 LoraLoaderModelOnly 实际引用:')
    for nid, ct, model in loaders_with_models(allw):
        if ct == 'LoraLoaderModelOnly':
            print('    节点%-5s %s' % (nid, model))
    print('  整合版 CLIPLoader 实际引用:')
    for nid, ct, model in loaders_with_models(allw):
        if ct == 'CLIPLoader':
            print('    节点%-5s %s' % (nid, model))
