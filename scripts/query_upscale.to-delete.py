import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
info = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/object_info/UpscaleModelLoader', timeout=20).read())
spec = (info.get('UpscaleModelLoader') or {}).get('input', {}).get('required', {})
for k, v in spec.items():
    if isinstance(v, list) and v and isinstance(v[0], list):
        names = v[0]
        print('UpscaleModelLoader %s: 选项数=%d' % (k, len(names)))
        print('  选项(前12):', names[:12])
        hit = [n for n in names if '4x' in str(n).lower() or 'ultra' in str(n).lower()]
        print('  含4x-UltraSharp:', hit)