import sqlite3, json
conn = sqlite3.connect('server/_work_snapshot.db'); conn.row_factory = sqlite3.Row
sid = '83e65ef4-d465-413c-86a2-9183cf76b3b6'
for r in conn.execute('SELECT "index",shot_type,camera_movement,camera_angle,focal_length,duration,description,dialogue,voiceover,image_prompt FROM shots WHERE segment_id=? ORDER BY "index"', (sid,)):
    d = dict(r)
    print('--- SHOT', d['index'], '---')
    print(json.dumps(d, ensure_ascii=False, indent=1))
