import io
p = r'd:\AI\manju_agent\qq_bridge\src\plugins\qq_bridge\pic\editor_page.html'
s = io.open(p, encoding='utf-8').read()

old = ".pv-hint .pill{padding:2px 8px;border-radius:999px;background:rgba(0,229,255,.12);color:var(--accent);font-weight:600;display:inline-flex;align-items:center;justify-content:center;min-width:84px;min-height:20px;visibility:hidden}"
new = ".pv-hint .pill{padding:2px 8px;border-radius:999px;background:rgba(0,229,255,.12);color:var(--accent);font-weight:600;display:inline-flex;align-items:center;justify-content:center;min-width:84px;height:20px;line-height:1;visibility:hidden}"
assert old in s, 'pill css (v2) not found!'
s = s.replace(old, new)
io.open(p, 'w', encoding='utf-8').write(s)
print('height locked :', 'height:20px;line-height:1' in s)
