const Database = require('better-sqlite3')
const fs = require('fs')
const candidates = [
  'D:/AI/manju_agent/server/_work_snapshot.db',
  'D:/AI/manju_agent/data/manju_app.db',
]
for (const p of candidates) {
  if (!fs.existsSync(p)) { console.log('skip', p); continue }
  console.log('=========', p, '=========')
  const db = new Database(p, { readonly: true })
  // 找 image_tasks 表是否存在 + schema
  const tbl = db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name='image_tasks'").get()
  if (!tbl) {
    console.log('NO image_tasks table')
    db.close(); continue
  }
  // 今天 (2026-09-02) 图生图任务
  const today = '2026-09-02'
  const i2i = db.prepare("SELECT COUNT(*) AS c FROM image_tasks WHERE mode='i2i' AND created_at LIKE ?").get(today + '%')
  const i2iAll = db.prepare("SELECT COUNT(*) AS c FROM image_tasks WHERE mode='i2i'").get()
  const t2i = db.prepare("SELECT COUNT(*) AS c FROM image_tasks WHERE mode='t2i' AND created_at LIKE ?").get(today + '%')
  const all = db.prepare("SELECT COUNT(*) AS c FROM image_tasks WHERE created_at LIKE ?").get(today + '%')
  console.log('today i2i:', i2i.c, 't2i:', t2i.c, 'all today:', all.c, '| total i2i ever:', i2iAll.c)
  // 最近 10 条 i2i（按 created_at 倒序）
  const recent = db.prepare("SELECT id,mode,status,created_at,image_url,prompt FROM image_tasks WHERE mode='i2i' ORDER BY created_at DESC LIMIT 10").all()
  console.log('recent i2i 10:', JSON.stringify(recent, null, 2))
  // 状态分布 i2i
  const st = db.prepare("SELECT status, COUNT(*) AS c FROM image_tasks WHERE mode='i2i' GROUP BY status").all()
  console.log('i2i status:', JSON.stringify(st))
  db.close()
}