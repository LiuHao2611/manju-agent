import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
PID = '5c45e278-b350-4ec6-a6ae-f7fcd35aa603'
h = json.loads(urllib.request.urlopen(
    'http://127.0.0.1:8188/history/' + PID, timeout=10).read())
info = h.get(PID) or {}
st = info.get('status') or {}
print('status_str=%s completed=%s' % (st.get('status_str'), st.get('completed')))
print()
print('--- 执行消息顺序（executing / cached / error）---')
for m in (st.get('messages') or []):
    if not (isinstance(m, (list, tuple)) and len(m) >= 2):
        continue
    typ, d = m[0], m[1]
    if not isinstance(d, dict):
        continue
    if typ == 'executing':
        nid = d.get('node')
        if nid is None:
            continue
        print('  EXEC node=%-4s' % nid)
    elif typ == 'execution_cached':
        print('  CACHED nodes=%s' % (d.get('nodes'),))
    elif typ in ('execution_error', 'execution_interrupted'):
        print('  %s -> %s' % (typ, json.dumps(d, ensure_ascii=False)[:400]))
print()
print('--- outputs 节点 ---')
for nid, o in (info.get('outputs') or {}).items():
    print('  node %s keys=%s' % (nid, list(o.keys()) if isinstance(o, dict) else type(o)))