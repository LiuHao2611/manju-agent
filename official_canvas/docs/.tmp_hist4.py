import json
with open('official_hist_messages_20260924.json', encoding='utf-8') as f:
    data = json.load(f)
# 5525578 会话全部 thinking/progress/message 完整内容（不截断）
msgs = [m for m in data if m.get('conversation_id')==5525578]
print("total:", len(msgs))
for m in msgs:
    mt = m.get('message_type')
    if mt in ('thinking','progress'):
        print(f"[{m.get('id')}] {m.get('role')} {mt} step={m.get('step')} cur={m.get('current_step')} tot={m.get('total_steps')} src={m.get('source')} {m.get('ctime')}")
        print(f"   content: {m.get('content')}")
        print()
