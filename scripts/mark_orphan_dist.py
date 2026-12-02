# -*- coding: utf-8 -*-
"""标记 frontend/dist/assets 中的孤儿构建产物（未被任何入口引用）。

判定：从 index.html 出发做「引用传递闭包」——
  入口 js → 它 import 的 chunk → 再递归，
闭包之外的 .js/.css 即孤儿。图片/字体一律跳过（可能被 CSS/JS 间接引用）。
按用户偏好（memory 92775020）：不直接删除，重命名为 *.to-delete 交给用户处置。
"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

DIST = r'D:\AI\manju_agent\frontend\dist'
ASSETS = os.path.join(DIST, 'assets')

with open(os.path.join(DIST, 'index.html'), encoding='utf-8') as f:
    html = f.read()

# 入口：index.html 直接引用的 js/css
entry = set(re.findall(r'(?:src|href)="(?:/assets/)?([A-Za-z0-9_.\\-]+\.(?:js|css))"', html))
entry = {os.path.basename(e) for e in entry}

ASSET_REF = re.compile(r'([A-Za-z0-9_.\-]+\.(?:js|css))')
seen = set()
queue = [e for e in entry if (os.path.exists(os.path.join(ASSETS, e)))]

# 传递闭包：沿 import/url 引用递归
while queue:
    name = queue.pop()
    if name in seen:
        continue
    seen.add(name)
    path = os.path.join(ASSETS, name)
    if not os.path.exists(path):
        continue
    with open(path, encoding='utf-8', errors='replace') as f:
        txt = f.read()
    for ref in set(ASSET_REF.findall(txt)):
        ref = os.path.basename(ref)
        if ref not in seen and os.path.exists(os.path.join(ASSETS, ref)):
            queue.append(ref)

all_assets = sorted(
    f for f in os.listdir(ASSETS)
    if f.endswith(('.js', '.css')) and not f.endswith('.to-delete')
)
orphans = [f for f in all_assets if f not in seen]

total_bytes = 0
for f in orphans:
    p = os.path.join(ASSETS, f)
    total_bytes += os.path.getsize(p)

print('index.html 入口:', sorted(entry))
print('传递闭包引用到的 chunk =', len(seen))
for s in sorted(seen):
    print('   [保留]', s)
print('\n孤儿 chunk =', len(orphans), '(约 %.1f MB)' % (total_bytes / 1024 / 1024))
for f in orphans:
    print('   [孤儿]', f, '%.0f KB' % (os.path.getsize(os.path.join(ASSETS, f)) / 1024))

if '--apply' in sys.argv:
    n = 0
    for f in orphans:
        src = os.path.join(ASSETS, f)
        dst = src + '.to-delete'
        try:
            os.rename(src, dst)
            n += 1
        except Exception as e:
            print('  ! 重命名失败 %s : %s' % (f, e))
    print('\n已标记 %d 个孤儿为 .to-delete（未物理删除，可自行清理）' % n)
else:
    print('\n（dry-run：加 --apply 才执行重命名）')
