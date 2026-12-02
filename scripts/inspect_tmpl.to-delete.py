import sqlite3, json

DB = 'server/_work_snapshot.db'
con = sqlite3.connect(DB, timeout=10)
cur = con.cursor()
cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
r = cur.fetchone()
con.close()
data = json.loads(r[1])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
for t in tmpls:
    if t.get('id') == 'tpl_1dc29df5':
        wf = t['workflow']
        if isinstance(wf, str):
            wf = json.loads(wf)
        print('total nodes:', len(wf))
        for nid, n in wf.items():
            ct = n.get('class_type')
            print('%s  %-32s  %s' % (nid, ct, json.dumps(n.get('inputs'), ensure_ascii=False)))
        break
