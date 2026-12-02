import io, re, json

LOG = 'logs/backend.log'
lines = io.open(LOG, encoding='utf-8').read().splitlines()
cnt = 0
for ln in lines:
    if 'model_http_error' not in ln or '/prompt' not in ln:
        continue
    i = ln.find('{')
    if i < 0:
        continue
    try:
        row = json.loads(ln[i:])
    except Exception:
        continue
    req = row.get('request')
    if not isinstance(req, str):
        continue
    try:
        prompt = json.loads(req).get('prompt', {})
    except Exception:
        continue
    cnt += 1
    print('===== /prompt submission #%d =====' % cnt)
    for nid, n in prompt.items():
        ct = n.get('class_type') if isinstance(n, dict) else ''
        if ct == 'ComfyMathExpression':
            print('NODE', nid, ct, 'inputs=', json.dumps(n.get('inputs'), ensure_ascii=False))
    print('--- primitive-ish nodes ---')
    for nid, n in prompt.items():
        ct = n.get('class_type') if isinstance(n, dict) else ''
        if re.search(r'Primitive|Integer|Float|Number|Math', ct, re.I):
            print(nid, ct, json.dumps(n.get('inputs'), ensure_ascii=False))
