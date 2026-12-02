import urllib.request, json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=5', timeout=10).read())
for pid, info in h.items():
    if not isinstance(info, dict):
        continue
    status = info.get('status')
    messages = info.get('messages', [])
    err = ''
    for m in messages:
        if isinstance(m, list) and len(m) >= 2:
            t = m[0]
            d = m[1] if isinstance(m[1], dict) else {}
            if t in ('execution_error', 'execution_interrupted', 'error', 'critical'):
                err += '| %s: %s' % (t, json.dumps(d, ensure_ascii=False)[:200])
    print('PID=%s status=%s msgs=%d err=%s' % (pid, status, len(messages), err[:400]))
    # 也看 outputs 节点是否有产出
    out = info.get('outputs', {})
    if out:
        print('  outputs keys:', list(out.keys())[:5])
    else:
        print('  outputs: <empty>')