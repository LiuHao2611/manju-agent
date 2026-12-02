import json
with open('official_hist_messages_20260924.json', encoding='utf-8') as f:
    data = json.load(f)
# 找 5553198 会话的全部消息
msgs = [m for m in data if m.get('conversation_id')==5553198]
print("total msgs for 5553198:", len(msgs))
for m in msgs:
    c = m.get('content','')
    print(f"[{m.get('id')}] {m.get('role')} {m.get('message_type')} {m.get('ctime')} :: {c[:90]}")
