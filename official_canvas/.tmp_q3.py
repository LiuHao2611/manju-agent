import json
# 找本次会话99相关请求日志
try:
    with open('request_log.jsonl', encoding='utf-8') as f:
        lines = f.readlines()
    print("total lines:", len(lines))
    # 找 conv 99 / 最近20行
    for l in lines[-30:]:
        try:
            d = json.loads(l)
            s = json.dumps(d, ensure_ascii=False)[:200]
            print(s)
        except Exception as e:
            print("ERR", e, l[:100])
except Exception as e:
    print("open err", e)
