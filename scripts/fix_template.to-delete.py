import sqlite3, json, re

DB = 'server/_work_snapshot.db'
con = sqlite3.connect(DB, timeout=10)
cur = con.cursor()
cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
r = cur.fetchone()
data = json.loads(r[1])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])


def fix_wf(wf):
    if isinstance(wf, str):
        wf = json.loads(wf)
    for nid, n in wf.items():
        if not isinstance(n, dict) or n.get('class_type') != 'ComfyMathExpression':
            continue
        inp = n.get('inputs', {})
        # 若被错误合并成 values dict，展开回点分隔键
        if isinstance(inp.get('values'), dict):
            vd = inp.pop('values')
            for kk, vv in vd.items():
                inp['values.' + kk] = vv
        # 补缺失变量（表达式用到但未连接的单字母变量，默认 1）
        expr = inp.get('expression') or ''
        for var in set(re.findall(r'[a-zA-Z]+', expr)):
            if len(var) == 1 and 'a' <= var <= 'z' and ('values.' + var) not in inp:
                inp['values.' + var] = 1
        print('  fixed node', nid, '-> inputs=', json.dumps(inp, ensure_ascii=False))
    return wf


changed = []
for t in tmpls:
    if t.get('id') in ('tpl_1dc29df5', 'tpl_e6b4584c'):
        wf = t['workflow']
        if isinstance(wf, str):
            wf = json.loads(wf)
        new = fix_wf(wf)
        t['workflow'] = json.dumps(new, ensure_ascii=False)
        changed.append(t.get('id'))

cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'", (json.dumps(data, ensure_ascii=False),))
con.commit()
con.close()
print('DB_UPDATED', changed)
