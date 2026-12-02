import glob, io, json, os

base = r'D:/AI/ComfyUI-aki-v3.2/ComfyUI/user/default/workflows'
files = glob.glob(os.path.join(base, '*.json'))
print('workflow files:', [os.path.basename(f) for f in files])
for f in files:
    try:
        d = json.load(io.open(f, encoding='utf-8'))
    except Exception as e:
        print('  skip', f, e); continue
    nodes = d.get('nodes') if isinstance(d, dict) else None
    if not isinstance(nodes, list):
        continue
    for n in nodes:
        if not isinstance(n, dict):
            continue
        t = n.get('type', '')
        if 'Math' in t or 'ComfyMath' in t:
            print('FILE', os.path.basename(f), 'NODE', n.get('id'), t)
            print('  widgets_values =', json.dumps(n.get('widgets_values'), ensure_ascii=False))
            print('  inputs          =', json.dumps(n.get('inputs'), ensure_ascii=False))
