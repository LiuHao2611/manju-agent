import urllib.request
h = urllib.request.urlopen('http://127.0.0.1:8080/pic/theme-editor').read().decode('utf-8', 'replace')
print('min-width:84px in served :', 'min-width:84px' in h)
print('visibility:hidden pill   :', 'visibility:hidden' in h)
print('style.visibility in served:', 'style.visibility' in h)
print('OLD display toggle gone  :', "style.display" not in h)
for l in h.splitlines():
    if 'pv-hint .pill' in l:
        print('  >>', l.strip())
