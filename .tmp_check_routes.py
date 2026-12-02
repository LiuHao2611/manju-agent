import re
with open('D:\\AI\\manju_agent\\server\\_vendor\\routers_compiled.py', 'r', encoding='utf-8') as f:
    source = f.read()
routes = re.findall(r"@api\.(get|post|put|delete|patch)\s*\(['\"]([^'\"]+)", source)
print('Number of @api routes:', len(routes))
for method, path in routes[:10]:
    print(f'  {method.upper()} {path}')
