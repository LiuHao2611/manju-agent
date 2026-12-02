"""对比 高清放大ZIT.json 与 整合版.json 里同一组工作流的连线，定位"复制后断联"的节点。"""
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


def node_index(w):
    """返回 {id: node} 与 {link_id: link}"""
    nodes = {str(n['id']): n for n in (w.get('nodes') or []) if n.get('id') is not None}
    links = {}
    for l in (w.get('links') or []):
        if isinstance(l, list) and len(l) >= 5:
            links[l[0]] = l
    return nodes, links


def broken_links(w, name):
    """检测断联：inputs[].link 引用了不存在的 link_id，或源节点不在节点表里。"""
    nodes, links = node_index(w)
    broken = []
    for nid, n in nodes.items():
        for inp in (n.get('inputs') or []):
            if not isinstance(inp, dict) or not inp.get('name'):
                continue
            lid = inp.get('link')
            if lid is None:
                continue
            if lid not in links:
                broken.append((nid, n.get('type'), inp['name'],
                               'link_id=%s 不在 links[]' % lid))
                continue
            l = links[lid]
            src = str(l[1])
            if src not in nodes:
                broken.append((nid, n.get('type'), inp['name'],
                               '源节点 %s 不存在（link_id=%s）' % (src, lid)))
    print('=== %s ===' % name)
    print('  nodes=%d links=%d 断联=%d' % (len(nodes), len(links), len(broken)))
    for b in broken:
        print('   节点%-4s %-38s 输入「%s」 -> %s' % (b[0], b[1][:38], b[2], b[3]))
    return nodes, links, broken


zit = load('高清放大ZIT.json')
allw = load('整合版.json')

print('=== 格式判断 ===')
for nm, w in [('高清放大ZIT', zit), ('整合版', allw)]:
    print('  %-12s top_keys=%s' % (nm, list(w.keys())[:10]))
    if isinstance(w.get('nodes'), list):
        print('      UI Save: nodes=%d links=%d groups=%d'
              % (len(w['nodes']), len(w.get('links') or []), len(w.get('groups') or [])))

print()
znodes, zlinks, zbroken = broken_links(zit, '高清放大ZIT.json')
print()
anodes, alinks, abroken = broken_links(allw, '整合版.json')

# 对比：高清放大ZIT 里每个节点的 inputs 连线情况 vs 整合版里同类型节点
print()
print('=== 按 (type,title) 对比两文件里同一节点的输入连线 ===')
def sig_inputs(nodes, links):
    """{(type,title): {input_name: (has_link, src_type)}}"""
    out = {}
    for nid, n in nodes.items():
        key = (n.get('type'), n.get('title'))
        d = {}
        for inp in (n.get('inputs') or []):
            if not isinstance(inp, dict) or not inp.get('name'):
                continue
            lid = inp.get('link')
            if lid is None:
                d[inp['name']] = (False, None)
            elif lid in links:
                src = str(links[lid][1])
                d[inp['name']] = (True, (nodes.get(src) or {}).get('type'))
            else:
                d[inp['name']] = (False, 'BROKEN_LINK')
        out.setdefault(key, []).append((nid, d))
    return out

zsig = sig_inputs(znodes, zlinks)
asig = sig_inputs(anodes, alinks)

for key in sorted(zsig.keys(), key=lambda k: (k[0] or '')):
    if key not in asig:
        continue
    for znid, zd in zsig[key]:
        # 在整合版里找同 key 的节点，比较每个输入
        for anid, ad in asig[key]:
            diffs = []
            for iname, (z_has, z_src) in zd.items():
                a_has, a_src = ad.get(iname, (None, None))
                if a_has is None:
                    continue
                if a_has and not z_has:
                    diffs.append('   输入「%s」: 整合版已连 -> %s ；高清放大ZIT **未连接(断)**'
                                 % (iname, a_src))
                elif a_has and z_has and a_src != z_src:
                    diffs.append('   输入「%s」: 源类型 整合版=%s vs ZIT=%s'
                                 % (iname, a_src, z_src))
            if diffs:
                print('  节点 %s (%s, title=%s) id=%s' % (znid, key[0], key[1], znid))
                for d_ in diffs:
                    print(d_)