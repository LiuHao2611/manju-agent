import urllib.request, json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
d = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/queue', timeout=10).read())
for q, items in [('RUNNING', d.get('queue_running') or []), ('PENDING', d.get('queue_pending') or [])]:
    print('=====', q, 'count=%d =====' % len(items))
    for it in items:
        if isinstance(it, list) and len(it) >= 2:
            pid = it[1]
            print('  pid=%s' % pid)
            try:
                if len(it) >= 3 and isinstance(it[2], dict):
                    p = it[2].get('prompt', {})
                    nodes = list(p.keys())[:3]
                    first = p.get(nodes[0], {}) if nodes else {}
                    print('    first node class:', first.get('class_type'))
                    txt = str(first.get('inputs', {}).get('text', ''))[:80]
                    print('    text:', txt)
            except Exception as e:
                print('    parse err', e)
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=10', timeout=10).read())
print('HISTORY keys:', list(h.keys()) if isinstance(h, dict) else type(h))
if isinstance(h, dict) and h:
    for k, v in list(h.items())[:5]:
        if isinstance(v, dict):
            print('  hist %s -> status=%s' % (k, v.get('status')))