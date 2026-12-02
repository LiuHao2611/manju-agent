"""查最近 5 条 ComfyUI 执行的 prompt_id、outputs 节点、executing 序列、error。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history?max_items=5', timeout=10).read())
for pid, info in h.items():
    if not isinstance(info, dict):
        continue
    st = info.get('status') or {}
    msgs = st.get('messages') or []
    exec_nodes = [m[1].get('node') for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] == 'executing' and isinstance(m[1], dict)]
    errs = [m[1] for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] in ('execution_error', 'execution_interrupted')]
    print('PID=%s status=%s' % (pid[:12], st.get('status_str')))
    print('  outputs 节点: %s' % list((info.get('outputs') or {}).keys()))
    print('  executing 序列: %s' % exec_nodes)
    if errs:
        print('  ERROR: %s' % json.dumps(errs, ensure_ascii=False)[:500])
    # prompt 字段：节点 5/14 输入
    pr = info.get('prompt')
    if isinstance(pr, list) and pr:
        pd = pr[0]
        for nid in ('5', '14'):
            n = pd.get(nid)
            if n:
                print('  节点%s inputs=%s' % (nid, json.dumps(n.get('inputs'), ensure_ascii=False)[:300]))
    print()
