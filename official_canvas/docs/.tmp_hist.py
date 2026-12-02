import json, re
# 1) 官方历史消息真值：看 thinking 序列结构
with open('official_hist_messages_20260924.json', encoding='utf-8') as f:
    data = json.load(f)
# 打印结构概要
def walk(o, depth=0):
    if depth > 2: return
    if isinstance(o, dict):
        for k, v in list(o.items())[:6]:
            print("  "*depth + f"{k}: {type(v).__name__}" + (f" len={len(v)}" if isinstance(v,(list,dict,str)) else ""))
            walk(v, depth+1)
    elif isinstance(o, list) and o:
        print("  "*depth + f"[0]: {type(o[0]).__name__}")
        walk(o[0], depth+1)
walk(data)
print("=== top keys:", list(data.keys()) if isinstance(data, dict) else "list")
