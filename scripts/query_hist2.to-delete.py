"""查最新一次执行的 history：输出了哪些节点、是否有 executing/error 消息。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=2', timeout=10).read())
for pid, info in h.items():
    if not isinstance(info, dict):
        continue
    st = info.get('status') or {}
    print('PID=%s status_str=%s completed=%s' % (pid, st.get('status_str'), st.get('completed')))
    print('  outputs 节点:', list((info.get('outputs') or {}).keys()))
    for nid, o in (info.get('outputs') or {}).items():
        print('    node %s -> %s' % (nid, json.dumps(o, ensure_ascii=False)[:150]))
    msgs = st.get('messages') or []
    print('  messages 类型统计:', [m[0] for m in msgs if isinstance(m, (list, tuple))])
    for m in msgs:
        if isinstance(m, (list, tuple)) and len(m) >= 2:
            typ, d = m[0], m[1]
            if typ in ('execution_error', 'execution_interrupted'):
                print('    %s -> %s' % (typ, json.dumps(d, ensure_ascii=False)[:400]))
    print()
