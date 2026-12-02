import urllib.request
h = urllib.request.urlopen('http://127.0.0.1:8080/pic/theme-editor').read().decode('utf-8', 'replace')
print('touch-action in served:', 'touch-action' in h)
print('user-drag in served   :', 'user-drag' in h)
print('draggable=false in served:', 'draggable="false"' in h)
for l in h.splitlines():
    if 'touch-action' in l or 'user-drag' in l or 'draggable' in l:
        print('  >>', l.strip())
