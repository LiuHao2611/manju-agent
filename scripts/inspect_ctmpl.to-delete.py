import io, json
p = r'D:/AI/ComfyUI-aki-v3.2/ComfyUI/user/default/comfy.templates.json'
d = json.load(io.open(p, encoding='utf-8'))
items = d.get('templates') if isinstance(d, dict) and isinstance(d.get('templates'), list) else ([d] if isinstance(d, dict) else (d if isinstance(d, list) else []))
print('item count:', len(items))
for it in items:
    if not isinstance(it, dict):
        continue
    wf = it.get('workflow') or it.get('prompt') or it.get('data')
    if isinstance(wf, str):
        try: wf = json.loads(wf)
        except Exception: continue
    if not isinstance(wf, dict):
        continue
    has_us = False
    cm_nodes = []
    if isinstance(wf.get('nodes'), list):
        has_us = any(n.get('type') == 'UltimateSDUpscale' for n in wf['nodes'])
        cm_nodes = [(n.get('id'), n.get('type')) for n in wf['nodes'] if n.get('type') == 'ComfyMathExpression']
        fmt = 'UI_SAVE nodes=%d' % len(wf['nodes'])
    else:
        has_us = any(n.get('class_type') == 'UltimateSDUpscale' for n in wf.values())
        cm_nodes = [(nid, n.get('class_type')) for nid, n in wf.items() if isinstance(n, dict) and n.get('class_type') == 'ComfyMathExpression']
        fmt = 'API nodes=%d' % len(wf)
    if has_us:
        print('TEMPLATE name=%r %s comfy_math=%s' % (it.get('name'), fmt, cm_nodes))
