import json
with open('official_hist_messages_20260924.json', encoding='utf-8') as f:
    data = json.load(f)
from collections import Counter
c = Counter(m.get('conversation_id') for m in data)
print("conversations:", dict(c))
# 打印所有 thinking / progress 消息（剧本相关）
for m in data:
    if m.get('message_type') in ('thinking','progress') and ('方案' in (m.get('content') or '') or '字' in (m.get('content') or '')[:2]):
        print(f"[{m.get('id')}] cid={m.get('conversation_id')} {m.get('message_type')} {m.get('ctime')} :: {(m.get('content') or '')[:80]}")
