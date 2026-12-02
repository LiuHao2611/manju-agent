"""查真实DB _work_snapshot.db"""
import sqlite3
import sys
sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect(r'D:\AI\manju_agent\server\_work_snapshot.db')
cur = c.cursor()
cur.execute('SELECT shot_id, description, image_prompt, voiceover, dialogue, setting, negative_prompt FROM shots WHERE segment_id=?', ('6f0c54b6-5d76-40f3-87a5-5c139996ff00',))
for r in cur.fetchall():
    for k, v in zip(['shot_id', 'description', 'image_prompt', 'voiceover', 'dialogue', 'setting', 'negative_prompt'], r):
        s = v[:60] + '...' if isinstance(v, str) and len(v) > 60 else v
        status = '✅' if v not in (None, '', b'') else '❌'
        print(f'  {status} {k:18s} = {s!r}')
    print('---')
print()
cur.execute('SELECT COUNT(*) FROM shots')
print(f'Total shots in DB: {cur.fetchone()[0]}')
cur.execute('SELECT COUNT(*) FROM segments')
print(f'Total segments in DB: {cur.fetchone()[0]}')
cur.execute('SELECT COUNT(*) FROM projects')
print(f'Total projects in DB: {cur.fetchone()[0]}')
