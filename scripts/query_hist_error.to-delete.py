"""查最近 3 次执行的 outputs 节点 + execution_error 详情。确认 USUO 链被剪枝的真实原因。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=3', timeout=10).read())
for pid, info in h.items():
    if not isinstance(info, dict):
        continue
    st = info.get('status') or {}
    msgs = st.get('messages') or []
    errs = [m[1] for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] == 'execution_error']
    print('PID=%s status=%s' % (pid[:12], st.get('status_str')))
    print('  outputs:', list((info.get('outputs') or {}).keys()))
    if errs:
        for e in errs:
            print('  ERROR:', json.dumps(e, ensure_ascii=False)[:900])
    else:
        print('  无 execution_error')
    print()