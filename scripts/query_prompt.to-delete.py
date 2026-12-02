"""查最新一次执行的 history：实际提交的 prompt 里节点 5/11/12/14 的输入，
以及 executing 消息序列。定位 USUO 链被剪枝（不报错跳过）的真实原因。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
pid = 'c7bcd3d8f56049dabf2826692c5260cc'
h = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/history/' + pid, timeout=10).read())
info = h.get(pid) or {}
pr = info.get('prompt')
print('history keys:', list(info.keys()))
print('prompt 字段类型:', type(pr).__name__)
if isinstance(pr, list):
    prompt_dict, extra, out_exec = pr[0], pr[1], pr[2]
    print('outputs_to_execute:', out_exec)
    for nid in ('4', '5', '11', '12', '14'):
        n = prompt_dict.get(nid)
        if n:
            print('  节点%s (%s) inputs=%s' % (nid, n.get('class_type'),
                  json.dumps(n.get('inputs'), ensure_ascii=False)[:400]))
        else:
            print('  节点%s 缺失', nid)
# executing 序列
msgs = (info.get('status') or {}).get('messages') or []
exec_nodes = [m[1].get('node') for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] == 'executing' and isinstance(m[1], dict)]
errs = [m[1] for m in msgs if isinstance(m, (list, tuple)) and len(m) >= 2 and m[0] in ('execution_error', 'execution_interrupted')]
print()
print('executing 节点序列:', exec_nodes)
if errs:
    print('ERROR:', json.dumps(errs, ensure_ascii=False)[:600])
else:
    print('无 execution_error')