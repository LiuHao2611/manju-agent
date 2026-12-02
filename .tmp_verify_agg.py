import urllib.request, json, sqlite3
c = sqlite3.connect('data/manju_app.db'); c.row_factory = sqlite8.Row if False else sqlite3.Row
v = json.loads(c.execute("SELECT value FROM settings WHERE key='modelSettings'").fetchone()['value'])
on = v['video']['online']
providers = [{'name':'主账号','provider':'volcano','baseUrl':on['baseUrl'],'apiKey':on['apiKey']}]
req = urllib.request.Request('http://127.0.0.1:7788/api/v1/video/online/models/aggregate',
    data=json.dumps({'providers':providers}).encode(),
    headers={'Content-Type':'application/json'}, method='POST')
r = urllib.request.urlopen(req, timeout=60)
body = json.loads(r.read().decode())
ms = body['data']['models']
print('count:', len(ms))
for m in ms: print(' ', m['id'], '(' + m.get('source','') + ')')