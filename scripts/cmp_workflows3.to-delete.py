"""检查 ZIT 节点 13/20 的全部 values 动态输入，以及对应在整合版里的连接，
确认断联范围（只有 c 还是 a/b/c 都断），并找出 ZIT 里应接的源节点。"""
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


def input_detail(nodes, links, nid):
    n = nodes.get(str(nid))
    out = []
    for inp in (n.get('inputs') or []):
        if not isinstance(inp, dict):
            continue
        name = inp.get('name')
        lid = inp.get('link')
        if lid is None:
            out.append('  %-12s (未连接, link=None)' % name)
        elif lid in links:
            s = str(links[lid][1])
            sn = nodes.get(s)
            wv = (sn or {}).get('widgets_values')
            out.append('  %-12s -> 节点%s(%s, widgets=%s)' % (name, s, (sn or {}).get('type'), wv))
        else:
            out.append('  %-12s (BROKEN link_id=%s)' % (name, lid))
    return out


# ZIT 里 13/20 的完整输入
for nid in ('13', '20'):
    print('=== ZIT 节点 %s (%s, title=%s) ===' % (nid, zn[nid].get('type'), zn[nid].get('title')))
    print('  widgets_values:', zn[nid].get('widgets_values'))
    for line in input_detail(zn, zl, nid):
        print(line)

# 整合版里找"宽/高"对应的节点（用 title 匹配 + type=ComfyMathExpression），列出全部输入
print()
print('=== 整合版里 "宽/高 数学表达式" 节点的 values 连接（取 title=宽/高 的前两组）===')
seen = {'宽': 0, '高': 0}
for nid, n in an.items():
    if n.get('type') == 'ComfyMathExpression' and n.get('title') in ('宽', '高', '宽，数学表达式', '高，数学表达式', '宽，数学表达式' , '高，数学表达式'):
        t = n.get('title')
        if seen.get(t.split('，')[0] if '，' in t else t, 0) >= 1:
            continue
        base = t.split('，')[0]
        if base not in seen:
            seen[base] = 0
        if seen[base] >= 1:
            continue
        seen[base] += 1
        print('--- 整合版节点 %s (title=%s) ---' % (nid, t))
        print('  widgets_values:', n.get('widgets_values'))
        for line in input_detail(an, al, nid):
            print(line)

# ZIT 关键源节点
print()
print('=== ZIT 里相关 PrimitiveFloat / 尺寸来源节点 ===')
for nid in ('10', '22', '4', '23'):
    n = zn.get(nid)
    if n:
        print('  节点 %s (%s, title=%s) widgets=%s' % (nid, n.get('type'), n.get('title'), n.get('widgets_values')))

# ZIT 里 13 的 a/b/c 表达式对应变量来源确认
print()
print('=== 结论：ZIT 节点 13/20 应接的 values.c 源 ===')
print('  ZIT 节点 22 = PrimitiveFloat title=边分块数 widgets=%s' % zn.get('22', {}).get('widgets_values'))
print('  建议：把 ZIT 节点 13、20 的 values.c 连到节点 22')
