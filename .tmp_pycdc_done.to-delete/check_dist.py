# -*- coding: utf-8 -*-
import glob, io, os, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

dist = r'D:\AI\manju_agent\frontend\dist\assets'
js = sorted(glob.glob(os.path.join(dist, '*.js')))
print('js chunks =', len(js))
for f in js:
    print('  %-46s %8d bytes  %s' % (os.path.basename(f), os.path.getsize(f),
          __import__('time').strftime('%m-%d %H:%M', __import__('time').localtime(os.path.getmtime(f)))))

probes = ['审核中心', '我的词库', '从图到故事', '看图触发', '反推入库', '存为钩子', '加入组合台']
print('\n--- probe in dist js ---')
blob = {}
for f in js:
    with open(f, encoding='utf-8', errors='replace') as fh:
        blob[f] = fh.read()
alltext = '\n'.join(blob.values())
for p in probes:
    print('%-10s : %s' % (p, 'FOUND' if p in alltext else 'MISSING'))

# 也检查 index.html
idx = r'D:\AI\manju_agent\frontend\dist\index.html'
with open(idx, encoding='utf-8', errors='replace') as fh:
    ht = fh.read()
print('\nindex.html scripts:')
import re
for m in re.findall(r'src="([^"]+\.js)"', ht):
    print('  ', m)
