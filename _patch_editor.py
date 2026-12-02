import io, sys
p = r'd:\AI\manju_agent\qq_bridge\src\plugins\qq_bridge\pic\editor_page.html'
s = io.open(p, encoding='utf-8').read()

reps = []

old_stage = """  .stage{display:flex;align-items:center;justify-content:center;height:clamp(240px,40vh,360px);padding:14px;
    background:repeating-conic-gradient(#0a0f1d 0% 25%,#0e1426 0% 50%) 0/16px 16px;
    border-radius:10px;overflow:hidden;position:relative}
  .stage img{max-width:100%;max-height:100%;height:auto;display:block;border-radius:8px;box-shadow:0 10px 30px rgba(0,0,0,.45);object-fit:contain}"""
new_stage = """  /* 预览区固定视口：禁止触摸滚动/回弹、禁止文字与图片被选中或拖拽，
     否则手指一碰图片浏览器就会生成跟随光标的拖影（看起来像预览窗口往下移、松手弹回）。*/
  .stage{display:flex;align-items:center;justify-content:center;height:clamp(240px,40vh,360px);padding:14px;
    background:repeating-conic-gradient(#0a0f1d 0% 25%,#0e1426 0% 50%) 0/16px 16px;
    border-radius:10px;overflow:hidden;position:relative;
    touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
  .stage img{max-width:100%;max-height:100%;height:auto;display:block;border-radius:8px;box-shadow:0 10px 30px rgba(0,0,0,.45);object-fit:contain;
    pointer-events:none;-webkit-user-drag:none;user-drag:none;-webkit-user-select:none;user-select:none}"""
assert old_stage in s, 'stage block not found!'
s = s.replace(old_stage, new_stage); reps.append('stage')

old_img = '      <img id="preview" alt="预览">'
new_img = '      <img id="preview" alt="预览" draggable="false">'
assert old_img in s, 'img tag not found!'
s = s.replace(old_img, new_img); reps.append('img')

old_js = "window.addEventListener('resize', () => { renderOverlay(); });"
new_js = old_js + "\n/* 兜底：阻止任何拖拽预览图/预览区产生拖影（部分浏览器忽略 -webkit-user-drag 时仍会拖）*/\n['stage','preview','pvOverlay'].forEach(id => { const el=$(''+id); if(el) el.addEventListener('dragstart', e => e.preventDefault()); });"
assert old_js in s, 'resize handler not found!'
s = s.replace(old_js, new_js); reps.append('js')

io.open(p, 'w', encoding='utf-8').write(s)
print('applied:', reps)
print('touch-action in file:', 'touch-action:none' in s)
print('draggable in file  :', 'draggable="false"' in s)
print('dragstart guard     :', "e => e.preventDefault" in s)
