"""查 UpscaleModelLoader 是否识别 4x-UltraSharp + 最近 5 次执行的 outputs/error。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 1) UpscaleModelLoader 选项
for t in ('UpscaleModelLoader', 'VAELoader'):
    try:
        info = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/object_info/' + t, timeout=20).read())
        spec = (info.get(t) or {}).get('input', {}).get('required', {})
        for k, v in spec.items():
            if isinstance(v, list) and v and isinstance(v[0], list):
                names = v[0]
                hit = [n for n in names if '4x' in str(n).lower() or 'ultra' in str(n).lower() or 'ae.safetensors' in str(n)]
                print('%s %s: 选项数=%d, 命中=%s' % (t, k, len(names), hit[:5]))
    except Exception as e:
        print('%s ERROR %s' % (t, e))

# 2) history
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=5', timeout=10).read())
for pid, info in h.items():
    if not isinstance(info, dict):
        continue
    st = info.get('status') or {}
    msgs = st.get('messages') or []
    errs = [m[1] for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] == 'execution_error']
    print('PID=%s status=%s outputs=%s %s' % (pid[:12], st.get('status_str'),
          list((info.get('outputs') or {}).keys()),
          ('ERR=' + json.dumps(errs, ensure_ascii=False)[:400]) if errs else '无error'))
