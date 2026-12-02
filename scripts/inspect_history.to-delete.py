import urllib.request, json

raw = urllib.request.urlopen('http://127.0.0.1:8188/history', timeout=10).read().decode('utf-8')
hist = json.loads(raw)
print('history items:', len(hist))
for pid, item in hist.items():
    prompt = item.get('prompt')
    wf = None
    if isinstance(prompt, list) and len(prompt) >= 2 and isinstance(prompt[1], dict):
        wf = prompt[1]
    elif isinstance(prompt, dict):
        wf = prompt.get('prompt', prompt)
    if not isinstance(wf, dict):
        continue
    for nid, n in wf.items():
        if isinstance(n, dict) and n.get('class_type') == 'ComfyMathExpression':
            inp = n.get('inputs', {})
            has_c = ('values' in inp and 'c' in (inp.get('values') or {})) or ('values.c' in inp) \
                    or inp.get('expression') == 'a * b / c'
            if has_c:
                print('PID', pid, 'NODE', nid)
                print('   expression =', inp.get('expression'))
                print('   inputs     =', json.dumps(inp, ensure_ascii=False))
