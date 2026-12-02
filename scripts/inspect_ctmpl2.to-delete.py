import io, json
p = r'D:/AI/ComfyUI-aki-v3.2/ComfyUI/user/default/comfy.templates.json'
d = json.load(io.open(p, encoding='utf-8'))
items = d if isinstance(d, list) else d.get('templates')
for it in items:
    if it.get('name') != '高清放大模板':
        continue
    wf = it.get('workflow') or it.get('prompt') or it.get('data')
    if isinstance(wf, str):
        wf = json.loads(wf)
    nodes = wf['nodes']
    print('total nodes:', len(nodes))
    types = [n.get('type') for n in nodes]
    print('types:', types)
    print('has flux2 unet?', 'UNETLoader' in types, ' has GetImageSize?', 'GetImageSize' in types, ' has UltimateSDUpscale?', 'UltimateSDUpscale' in types)
    for n in nodes:
        if n.get('type') == 'ComfyMathExpression':
            print('NODE', n.get('id'), 'comfy_math widgets_values=', json.dumps(n.get('widgets_values'), ensure_ascii=False))
            print('   inputs=', json.dumps(n.get('inputs'), ensure_ascii=False))
