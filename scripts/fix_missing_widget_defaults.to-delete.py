"""修复 DB 模板里所有节点缺失的 required widget 值。

根因：导入时某些 required widget 未写入 inputs，提交 ComfyUI 报
required_input_missing 导致 /t2i/edit 500。

本脚本遍历 DB 模板所有节点，对每个节点调用 /object_info/<class_type> 取 required
spec，把缺失的 widget 按以下规则补到 inputs（不覆盖已有值，包括 link 和用户
主动设的非默认）：

- spec[1].default 存在 → 填 default（如 BOOLEAN purge_cache=true、INT scale_to_length=1024）
- spec[0] 是 list（枚举）无 default → 填 spec[0][0]（ComfyUI UI 默认第一个枚举值，
  如 method="lanczos"、fit="letterbox"、aspect_ratio="original"）
- 其他（如 spec[0]="*" 通配类型 link）→ 不填（无 default，且通常由 link 注入）

幂等：重复运行无副作用。
"""
import sqlite3
import json
import sys
import urllib.parse
import urllib.request

DB = r'D:/AI/manju_agent/server/_work_snapshot.db'
COMFY_URL = 'http://127.0.0.1:8188'


def get_required_defaults(node_type):
    url = COMFY_URL + '/object_info/' + urllib.parse.quote(str(node_type))
    info = json.loads(urllib.request.urlopen(url, timeout=10).read().decode('utf-8'))
    req = ((info.get(node_type) or {}).get('input') or {}).get('required') or {}
    out = {}
    for name, spec in req.items():
        if not isinstance(spec, list) or not spec:
            continue
        t = spec[0]
        opt = spec[1] if len(spec) >= 2 else {}
        if not isinstance(opt, dict):
            opt = {}
        if 'default' in opt:
            out[name] = opt['default']
        elif isinstance(t, list) and t:
            # 枚举 widget 无 default，按 ComfyUI UI 默认第一个枚举值补
            out[name] = t[0]
    return out


con = sqlite3.connect(DB, timeout=10)
cur = con.cursor()
cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
r = cur.fetchone()
data = json.loads(r[1])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])

changed_ids = []
for t in tmpls:
    wf = t.get('workflow')
    if not wf:
        continue
    if isinstance(wf, str):
        wf = json.loads(wf)
    tpl_changed = False
    for nid, n in wf.items():
        if not isinstance(n, dict):
            continue
        ctype = n.get('class_type')
        if not ctype:
            continue
        try:
            defaults = get_required_defaults(ctype)
        except Exception:
            continue
        if not defaults:
            continue
        inp = n.setdefault('inputs', {})
        added = []
        for k, v in defaults.items():
            if k not in inp:
                inp[k] = v
                added.append('%s=%s' % (k, v))
                tpl_changed = True
        if added:
            print('  [%s node %s (%s)] added: %s' % (t.get('id'), nid, ctype, added))
    if tpl_changed:
        t['workflow'] = json.dumps(wf, ensure_ascii=False)
        changed_ids.append(t.get('id'))

if changed_ids:
    cur.execute("UPDATE settings SET value=? WHERE key='t2iTemplates'",
                (json.dumps(data, ensure_ascii=False),))
    con.commit()
con.close()
print('DB_UPDATED:', changed_ids)