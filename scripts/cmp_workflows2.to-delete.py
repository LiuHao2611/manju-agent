"""深入对比：整合版里高清放大组的 ComfyMathExpression.values.c 连到哪个节点，
该节点是否被复制进 ZIT 文件 —— 这是"复制后断联"的根因。"""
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


def index(w):
    nodes = {str(n['id']): n for n in (w.get('nodes') or []) if n.get('id') is not None}
    links = {}
    for l in (w.get('links') or []):
        if isinstance(l, list) and len(l) >= 5:
            links[l[0]] = l
    return nodes, links


zit = load('高清放大ZIT.json')
allw = load('整合版.json')
zn, zl = index(zit)
an, al = index(allw)


def src_of(nodes, links, nid, iname):
    """返回某节点某输入的源 {id, type, widgets_short} 或 None(未连接/BROKEN)"""
    n = nodes.get(str(nid))
    if not n:
        return None
    for inp in (n.get('inputs') or []):
        if isinstance(inp, dict) and inp.get('name') == iname:
            lid = inp.get('link')
            if lid is None:
                return {'connected': False}
            if lid not in links:
                return {'connected': 'BROKEN_LINK'}
            s = str(links[lid][1])
            sn = nodes.get(s)
            return {'connected': True, 'src_id': s,
                    'src_type': (sn or {}).get('type'),
                    'src_title': (sn or {}).get('title'),
                    'src_widgets': (sn or {}).get('widgets_values')}
    return None


print('=== 整合版里所有 ComfyMathExpression 的 values.c 连接 ===')
for nid, n in an.items():
    if n.get('type') == 'ComfyMathExpression':
        r = src_of(an, al, nid, 'values.c')
        print('  整合版节点 %-4s title=%s values.c=%s'
              % (nid, n.get('title'), r))

print()
print('=== ZIT 里所有 ComfyMathExpression 的 values.c 连接 ===')
for nid, n in zn.items():
    if n.get('type') == 'ComfyMathExpression':
        r = src_of(zn, zl, nid, 'values.c')
        wv = n.get('widgets_values')
        print('  ZIT 节点 %-4s title=%s values.c=%s widgets_values=%s'
              % (nid, n.get('title'), r, wv))

print()
print('=== 整合版里给 values.c 供值的 PrimitiveFloat 节点是否被复制进 ZIT ===')
# 收集整合版里所有 values.c 的源节点 id
src_ids = set()
for nid, n in an.items():
    if n.get('type') == 'ComfyMathExpression':
        r = src_of(an, al, nid, 'values.c')
        if isinstance(r, dict) and r.get('connected') is True:
            src_ids.add(r['src_id'])
print('  整合版 values.c 源节点 id =', sorted(src_ids, key=lambda x: int(x)))
for sid in sorted(src_ids, key=lambda x: int(x)):
    sn = an.get(sid)
    present = sid in zn
    print('    源节点 %s (%s) title=%s widgets=%s -> ZIT中存在? %s'
          % (sid, (sn or {}).get('type'), (sn or {}).get('title'),
             (sn or {}).get('widgets_values'), present))

print()
print('=== ZIT 里是否还有提供该值的 PrimitiveFloat（id 不同但等价）===')
for nid, n in zn.items():
    if n.get('type') == 'PrimitiveFloat':
        print('  ZIT 节点 %-4s title=%s widgets=%s' % (nid, n.get('title'), n.get('widgets_values')))
