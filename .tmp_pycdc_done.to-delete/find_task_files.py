# -*- coding: utf-8 -*-
import io, json, os, sys, sqlite3
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
TID = '084d1ae9-c7a2-4c8b-8558-79a6ca714782'
p = r'D:\AI\manju_agent\server\_work_snapshot.db'
c = sqlite3.connect(p); c.row_factory = sqlite3.Row
row = c.execute('SELECT task_id, status, result FROM image_tasks WHERE task_id=?', (TID,)).fetchone()
if not row:
    print('NOT FOUND'); sys.exit(0)
print('status =', row['status'])
print('--- result raw (first 1500 chars) ---')
print((row['result'] or '')[:1500])
print()
# parse
try:
    r = json.loads(row['result'])
    imgs = r.get('images') or []
    print('--- images[%d] ---' % len(imgs))
    for i, im in enumerate(imgs):
        print('  img[%d]:' % i)
        print('    url        =', im.get('url'))
        print('    local_path =', im.get('local_path'))
        print('    name       =', im.get('name'))
        # 实际磁盘检查
        for k in ('local_path', 'name'):
            v = im.get(k)
            if v:
                exists = os.path.isfile(v)
                print('    [%s exists: %s] %s' % (k, exists, v))
                if k == 'local_path' and not exists:
                    bn = os.path.basename(v)
                    for d in [r'D:\AI\manju_agent\outputs',
                              r'D:\AI\manju_agent\server\outputs',
                              r'D:\AI\manju_agent\server\outputs\references']:
                        cand = os.path.join(d, bn)
                        print('      probe:', cand, 'exists=', os.path.isfile(cand))
except Exception as e:
    print('parse err:', e)
c.close()