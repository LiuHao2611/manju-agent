import urllib.request, json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
d = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/queue', timeout=10).read())
for q, items in [('RUNNING', d.get('queue_running') or []), ('PENDING', d.get('queue_pending') or [])]:
    print('=====', q, 'count=%d =====' % len(items))
    for it in items:
        print('  item type=%s len=%d' % (type(it).__name__, len(it)))
        for i, sub in enumerate(it):
            if isinstance(sub, dict):
                print('    [%d] dict keys: %s' % (i, list(sub.keys())[:10]))
                if '1' in sub:
                    print('    [%d] node 1: %s' % (i, json.dumps(sub['1'], ensure_ascii=False)[:300]))
                if 'prompt' in sub:
                    print('    [%d] has prompt key with %d nodes' % (i, len(sub.get('prompt', {}))))
            else:
                print('    [%d] = %r' % (i, str(sub)[:200]))