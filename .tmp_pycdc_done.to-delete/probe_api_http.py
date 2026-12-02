import json, urllib.request, urllib.error
cases = [
    ('inspire_image_nokey', 'http://127.0.0.1:7788/api/v1/creative/inspire_image', 'POST', {'image_url': 'http://x'}),
    ('img2story_nokey', 'http://127.0.0.1:7788/api/v1/creative/img2story', 'POST', {'image_url': 'http://x'}),
    ('lex_review_badid', 'http://127.0.0.1:7788/api/v1/creative/lex/review', 'POST', {'pending_id': 'xxx', 'action': 'approve'}),
    ('lex_submit_empty_zh', 'http://127.0.0.1:7788/api/v1/creative/lex/submit', 'POST', {'items': [{'zh': ''}]}),
    ('personal_save_empty', 'http://127.0.0.1:7788/api/v1/creative/lex/personal_save', 'POST', {'zh': ''}),
    ('hook_save_empty_title', 'http://127.0.0.1:7788/api/v1/creative/hook_save', 'POST', {'title': ''}),
    ('director_eval_empty', 'http://127.0.0.1:7788/api/v1/creative/director_eval', 'POST', {}),
    ('hooks_list_ok', 'http://127.0.0.1:7788/api/v1/creative/hooks/list', 'GET', None),
]
for name, url, method, body in cases:
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=15)
        raw = r.read().decode()[:150]
        print('%-24s HTTP %s %s' % (name, r.status, raw))
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            msg = json.loads(raw).get('message', '')[:40]
            code = json.loads(raw).get('code')
        except Exception:
            msg, code = raw[:60], '?'
        print('%-24s HTTP %s code=%s msg=%s' % (name, e.code, code, msg))
