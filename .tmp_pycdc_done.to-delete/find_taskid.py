# -*- coding: utf-8 -*-
import io, sys, sqlite3
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
TID = '084d1ae9-c7a2-4c8b-8558-79a6ca714782'

for p in [r'D:\AI\manju_agent\data\manju_app.db', r'D:\AI\manju_agent\server\_work_snapshot.db']:
    print('=== db =', p)
    try:
        c = sqlite3.connect(p)
        tabs = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        hits = []
        for t in tabs:
            try:
                row = c.execute('SELECT task_id FROM ' + t +
                                ' WHERE task_id=? LIMIT 1', (TID,)).fetchone()
                if row:
                    hits.append(t)
            except Exception:
                pass
        if hits:
            for h in hits:
                print('  HIT (task_id 精确命中):', h)
        else:
            print('  (无 task_id 精确命中)')
        # 看 image_tasks 里该 task 的 local_path
        try:
            row = c.execute("SELECT task_id, status, source, type, params FROM image_tasks "
                            "WHERE task_id=?", (TID,)).fetchone()
            print('  image_tasks row =', row)
        except Exception as e:
            print('  image_tasks err =', e)
        c.close()
    except Exception as e:
        print('  ERR', e)
print()