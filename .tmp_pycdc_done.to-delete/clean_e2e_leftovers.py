# -*- coding: utf-8 -*-
"""清理 verify_creative_extras.mjs 的 E2E 遗留数据（仅按 E2E 前缀，绝不碰用户数据）。"""
import json
import sqlite3
import sys
import urllib.request

API = 'http://127.0.0.1:7788/api/v1'
DB = r'D:\AI\manju_agent\data\manju_app.db'


def post(path, body):
    req = urllib.request.Request(
        API + path, data=json.dumps(body).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except Exception as e:
        return getattr(e, 'code', 0)


c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

# 1) 待审队列里 E2E 前缀且仍 pending 的 → 驳回（离开队列）
rows = c.execute(
    "SELECT pending_id, zh FROM creative_lexicon_pending "
    "WHERE zh LIKE 'E2E%' AND status='pending'").fetchall()
n_rej = 0
for r in rows:
    st = post('/creative/lex/review', {'pending_id': r['pending_id'], 'action': 'reject'})
    if st == 200:
        n_rej += 1

# 2) 个人词库里 E2E 前缀的 → 删除
rows2 = c.execute(
    "SELECT pid, zh FROM creative_lexicon_personal WHERE zh LIKE 'E2E%'").fetchall()
n_del = 0
for r in rows2:
    st = post('/creative/lex/personal_remove', {'pid': r['pid']})
    if st == 200:
        n_del += 1

# 3) 词条统计 / 收藏里的 E2E 残留
n_stat = c.execute("DELETE FROM creative_word_stats WHERE zh LIKE 'E2E%'").rowcount
n_fav = c.execute("DELETE FROM creative_word_favorites WHERE zh LIKE 'E2E%'").rowcount
c.commit()

left_pend = c.execute(
    "SELECT COUNT(*) AS n FROM creative_lexicon_pending WHERE zh LIKE 'E2E%' AND status='pending'").fetchone()['n']
c.close()

print('驳回待审 %d 条 / 删除个人词库 %d 条 / 清统计 %d / 清收藏 %d'
      % (n_rej, n_del, n_stat, n_fav))
print('剩余 pending 状态的 E2E 记录 =', left_pend)
