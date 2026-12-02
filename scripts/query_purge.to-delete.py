import sqlite3, json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
con = sqlite3.connect(r'D:/AI/manju_agent/server/_work_snapshot.db', timeout=10)
cur = con.cursor()
cur.execute("SELECT key,value FROM settings WHERE key='t2iTemplates'")
r = cur.fetchone(); con.close()
data = json.loads(r[1])
tmpls = data if isinstance(data, list) else (data.get('custom') or [])
for t in tmpls:
    wf = t.get('workflow')
    if not wf: continue
    if isinstance(wf, str):
        wf = json.loads(wf)
    for nid, n in wf.items():
        if isinstance(n, dict) and n.get('class_type') == 'LayerUtility: PurgeVRAM V2':
            print('TEMPLATE:', t.get('id'), t.get('name'), 'node', nid)
            print('  inputs:', json.dumps(n.get('inputs', {}), ensure_ascii=False))
            # 同时打印该节点对应的 UI Save 原稿（如果模板存了 ui_workflow）
            if 'ui_workflow' in t:
                ui = t['ui_workflow']
                if isinstance(ui, str):
                    ui = json.loads(ui)
                for un in (ui.get('nodes') or []):
                    if un.get('id') == int(nid) or str(un.get('id')) == str(nid):
                        print('  UI widgets_values:', un.get('widgets_values'))
                        print('  UI inputs:', json.dumps(un.get('inputs', []), ensure_ascii=False))