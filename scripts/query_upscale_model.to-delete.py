"""查 UpscaleModelLoader 的 model_name 是否指向真实存在的文件。"""
import json
import os
import sqlite3
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT value FROM settings WHERE key='t2iTemplates'")
data = json.loads(cur.fetchone()[0])
con.close()
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
t = next((x for x in tmpls if x.get('id') == 'tpl_1dc29df5'), None)
wf = t['workflow']
if isinstance(wf, str):
    wf = json.loads(wf)

# 所有"资源类"输入（值带模型扩展名）
print('--- 工作流引用的所有资源文件 ---')
for nid, n in wf.items():
    if not isinstance(n, dict):
        continue
    for k, v in (n.get('inputs') or {}).items():
        if isinstance(v, str) and v.lower().endswith(
                ('.safetensors', '.ckpt', '.pt', '.pth', '.bin', '.gguf', '.onnx')):
            print('  节点 %-3s (%s) %s = %s' % (nid, n.get('class_type'), k, v))

# 用 /object_info 检查 UpscaleModelLoader 的合法选项
print()
print('--- UpscaleModelLoader 可用模型列表 ---')
try:
    info = json.loads(urllib.request.urlopen(
        'http://127.0.0.1:8188/object_info/UpscaleModelLoader', timeout=10).read())
    spec = info['UpscaleModelLoader']['input']['required'].get('model_name')
    opts = spec[0] if isinstance(spec, list) and isinstance(spec[0], list) else []
    print('  合法选项 count=%d' % len(opts))
    for o in opts[:20]:
        print('    - %s' % o)
    n19 = (wf.get('19') or {}).get('inputs') or {}
    mv = n19.get('model_name')
    print()
    print('  工作流 node19.model_name = %r' % mv)
    print('  是否在合法选项内: %s' % (mv in opts))
except Exception as e:
    print('  ERR', e)