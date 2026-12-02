import io, re, json
f = io.open('_prompt_lines.to-delete.txt', 'r', encoding='utf-8')
for l in f:
    if 'online_video_http_ok' not in l:
        continue
    m = re.search(r'"request":\s*"(.*)"', l)
    if not m:
        print('no request field'); continue
    raw = m.group(1)
    # undo JSON-string escaping
    raw = raw.replace('\\"', '"').replace('\\\\', '\\')
    try:
        req = json.loads(raw)
    except Exception as e:
        print('parse err', repr(e), raw[:200]); continue
    print('MODEL:', req.get('model'))
    print('=== CONTENT ===')
    for c in req.get('content', []):
        print('[' + c.get('type', '') + ']', c.get('text', '')[:2000])
    print('=== OTHER PARAMS ===')
    for k, v in req.items():
        if k not in ('model', 'content'):
            print(' ', k, '=', v)
