import sqlite3
p = r'D:\AI\manju_agent\data\manju_app.db'
c = sqlite3.connect(p)
sql = ("DELETE FROM creative_adoptions "
       "WHERE (card_title IS NULL OR card_title='') "
       "AND (card_json IS NULL OR card_json='' OR card_json='{}')")
cur = c.execute(sql)
print('deleted rows =', cur.rowcount)
c.commit()
rows = c.execute('SELECT adopt_id, card_title FROM creative_adoptions').fetchall()
print('remaining =', len(rows))
for r in rows:
    print('  ', r[0][:8], repr(r[1]))
c.close()
