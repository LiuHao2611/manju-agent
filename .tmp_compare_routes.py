import re
with open('D:\\AI\\manju_agent\\server\\_vendor\\routers_compiled.routes.txt', 'r', encoding='utf-8') as f:
    routes_lines = [l.strip() for l in f.readlines() if l.strip()]
routes_from_txt = set()
for line in routes_lines:
    parts = line.split()
    if len(parts) >= 2:
        routes_from_txt.add((parts[0], parts[1]))

with open('D:\\AI\\manju_agent\\server\\_vendor\\routers_compiled.py', 'r', encoding='utf-8') as f:
    source = f.read()
routes_from_py = set(re.findall(r"@api\.(get|post|put|delete|patch)\s*\(['\"]([^'\"]+)", source))
routes_from_py = set((m.upper(), p) for m, p in routes_from_py)

print('Routes in txt:', len(routes_from_txt))
print('Routes in py:', len(routes_from_py))
print('Missing in py:', routes_from_txt - routes_from_py)
print('Extra in py:', routes_from_py - routes_from_txt)
