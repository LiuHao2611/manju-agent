# -*- coding: utf-8 -*-
import json, urllib.request, urllib.error, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

KEY = 'ark-e6c0198a-c70b-4033-b4a0-9e0a655affd6-60936'
URL = 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'
BODY = {
    'model': 'deepseek-v4-flash-ga-260731',
    'messages': [
        {'role': 'system', 'content': '你是人工智能助手.'},
        {'role': 'user', 'content': '你好'},
    ],
    'temperature': 0.8,
}
req = urllib.request.Request(URL, method='POST',
    headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + KEY},
    data=json.dumps(BODY).encode('utf-8'))
try:
    r = urllib.request.urlopen(req, timeout=30)
    raw = r.read().decode('utf-8', errors='replace')
    print('status', r.status)
    try:
        j = json.loads(raw)
        print('model  =', j.get('model'))
        print('finish =', j.get('choices', [{}])[0].get('finish_reason'))
        print('content=', repr((j.get('choices', [{}])[0].get('message', {}) or {}).get('content', '')[:200]))
        print('usage  =', j.get('usage'))
        print('id     =', j.get('id'))
    except Exception as e:
        print('parse fail:', e)
        print('raw[:500]=', raw[:500])
except urllib.error.HTTPError as e:
    print('status', e.code)
    print('body   =', e.read().decode('utf-8', errors='replace')[:500])
except Exception as e:
    print('fail   =', e)