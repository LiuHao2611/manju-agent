import sqlite3, json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
con.close()
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)
print('TOP KEYS:', list(wf.keys())[:10])
print('IS_UI_SAVE (has nodes[]):', isinstance(wf.get('nodes'), list))
print('HAS_PROMPT_KEY:', 'prompt' in wf)
print()
if not isinstance(wf.get('nodes'), list):
    n5 = wf.get('5') or {}
    print('NODE 5 class_type:', n5.get('class_type'))
    print('NODE 5 inputs:')
    for k, v in (n5.get('inputs') or {}).items():
        print('   %-22s = %r' % (k, v))
    n13 = wf.get('13') or {}
    print()
    print('NODE 13 class_type:', n13.get('class_type'))
    print('NODE 13 inputs:', json.dumps(n13.get('inputs', {}), ensure_ascii=False))