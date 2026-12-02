import io
p = r'd:\AI\manju_agent\qq_bridge\src\plugins\qq_bridge\pic\editor_page.html'
s = io.open(p, encoding='utf-8').read()

# 1) CSS：让 pv-hint 的 pill 始终占位（inline-flex + 固定最小宽 + 默认隐藏），
#    这样悬停显示时不会改变行的高度，预览窗口不会被往下挤。
old_css = ".pv-hint .pill{padding:2px 8px;border-radius:999px;background:rgba(0,229,255,.12);color:var(--accent);font-weight:600}"
new_css = ".pv-hint .pill{padding:2px 8px;border-radius:999px;background:rgba(0,229,255,.12);color:var(--accent);font-weight:600;display:inline-flex;align-items:center;justify-content:center;min-width:84px;visibility:hidden}"
assert old_css in s, 'pill css not found'
s = s.replace(old_css, new_css)

# 2) HTML：初始用 visibility:hidden 占位，而不是 display:none（display:none 不占位会回流）
old_html = '<span class="pill" id="pvHitLabel" style="display:none"></span>'
new_html = '<span class="pill" id="pvHitLabel" style="visibility:hidden"></span>'
assert old_html in s, 'pill html not found'
s = s.replace(old_html, new_html)

# 3) JS：用 visibility 切换替代 display，避免悬停时整行回流把预览窗口挤下去
assert "$('pvHitLabel').style.display = ''" in s
s = s.replace("$('pvHitLabel').style.display = ''", "$('pvHitLabel').style.visibility = 'visible'")
assert "$('pvHitLabel').style.display = 'none'" in s
s = s.replace("$('pvHitLabel').style.display = 'none'", "$('pvHitLabel').style.visibility = 'hidden'")

io.open(p, 'w', encoding='utf-8').write(s)
print('pill css patched :', new_css != old_css)
print('html patched     :', new_html in s)
print('js visible patched:', "$('pvHitLabel').style.visibility = 'visible'" in s)
print('js hidden patched :', "$('pvHitLabel').style.visibility = 'hidden'" in s)
print('no display toggle left:', "$('pvHitLabel').style.display" not in s)
