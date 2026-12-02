# -*- coding: utf-8 -*-
"""官方前端基线对比工具
用法:
  python .tmp\snap_diff.py local          # 生成本地清单 local_manifest.json
  python .tmp\snap_diff.py compare <新抓目录>   # 新抓目录 vs V1 基线 → 版本变更报告
  python .tmp\snap_diff.py localdiff      # 本地 vs V1 基线 → 本地化差异报告（应只差 URL 替换）
  python .tmp\snap_diff.py diff <文件> <文件2>  # 两文件 diff 摘要（前 N 处变更）
"""
import io, os, sys, json, hashlib, time

ROOT = r'D:\AI\manju_agent'
SNAP = os.path.join(ROOT, 'official_canvas', 'snapshot')
V1_DIR = os.path.join(SNAP, 'official_v1')
V1_MAN = os.path.join(SNAP, 'official_v1_manifest.json')
LOCAL_MAN = os.path.join(SNAP, 'local_manifest.json')
LOCAL = os.path.join(ROOT, 'official_canvas')

def sha(d): return hashlib.sha256(d).hexdigest()

def scan_dir(root, prefix=''):
    """扫描目录全部文件 -> {rel: sha256}"""
    out = {}
    for dirpath, _, names in os.walk(root):
        for n in names:
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, root).replace('\\', '/')
            if prefix:
                rel = prefix + rel
            out[rel] = sha(io.open(full, 'rb').read())
    return out

def make_local():
    m = {'name': 'local_canvas', 'gen_time': time.strftime('%Y-%m-%d %H:%M:%S'),
         'note': '本地 official_canvas/ 全量文件哈希（含 URL 本地化改动后的当前状态）'}
    files = []
    for base, prefix in [(os.path.join(LOCAL, 'assets'), 'assets/'),
                         (os.path.join(LOCAL, 'seed'), 'seed/')]:
        for n in sorted(os.listdir(base)):
            p = os.path.join(base, n)
            if os.path.isfile(p):
                files.append({'rel': prefix + n, 'sha256': sha(io.open(p, 'rb').read()), 'size': os.path.getsize(p)})
    # index.html / api 真值
    ih = os.path.join(LOCAL, 'index.html')
    if os.path.exists(ih):
        files.append({'rel': 'index.html', 'sha256': sha(io.open(ih, 'rb').read()), 'size': os.path.getsize(ih)})
    m['files'] = sorted(files, key=lambda x: x['rel'])
    io.open(LOCAL_MAN, 'w', encoding='utf-8', newline='\n').write(json.dumps(m, ensure_ascii=False, indent=1))
    print('本地清单:', LOCAL_MAN, len(files), '文件')

def load_manifest(path):
    return {f['rel']: (f['sha256'], f.get('size', 0)) for f in json.loads(io.open(path, encoding='utf-8').read())['files']}

def compare(man_path, dir_path, title):
    base = load_manifest(man_path)
    cur = scan_dir(dir_path)
    bset, cset = set(base), set(cur)
    added = sorted(cset - bset)
    removed = sorted(bset - cset)
    changed = sorted(r for r in (bset & cset) if base[r][0] != cur[r])
    same = len(bset & cset) - len(changed)
    print('=' * 70)
    print('对比:', title)
    print('基线文件: %d | 当前文件: %d | 相同: %d' % (len(bset), len(cset), same))
    print('新增 %d 个:' % len(added))
    for r in added: print('  +', r)
    print('删除 %d 个:' % len(removed))
    for r in removed: print('  -', r)
    print('变更 %d 个:' % len(changed))
    for r in changed:
        print('  ~', r, '(%dB -> %dB)' % (base[r][1], cur[r] if False else os.path.getsize(os.path.join(dir_path, r))))
    return added, removed, changed

def diff_files(a, b, max_hunks=4, ctx=80):
    da = io.open(a, 'rb').read()
    db = io.open(b, 'rb').read()
    if da == db:
        print('  内容完全相同')
        return
    import difflib
    # bytes 级 SequenceMatcher（不丢字节）
    sm = difflib.SequenceMatcher(None, da, db)
    ops = [o for o in sm.get_opcodes() if o[0] != 'equal']
    print('  差异块 %d 处（前 %d）' % (len(ops), min(len(ops), max_hunks)))
    for tag, i1, i2, j1, j2 in ops[:max_hunks]:
        print('  [%s] 基线字节%d:%d 当前字节%d:%d' % (tag, i1, i2, j1, j2))
        if tag == 'replace':
            print('    基线: ' + repr(da[i1:i1+ctx])[:120])
            print('    当前: ' + repr(db[j1:j1+ctx])[:120])
        elif tag == 'insert':
            print('    新增: ' + repr(db[j1:j1+ctx])[:120])
        elif tag == 'delete':
            print('    删除: ' + repr(da[i1:i1+ctx])[:120])

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'local'
    if cmd == 'local':
        make_local()
    elif cmd == 'localdiff':
        compare(V1_MAN, LOCAL, '官方基线V1 vs 本地（应只差 URL 本地化/新增 stub 文件）')
    elif cmd == 'compare':
        d = sys.argv[2]
        compare(V1_MAN, d, '官方基线V1 vs 新抓目录 %s' % d)
    elif cmd == 'diff':
        diff_files(sys.argv[2], sys.argv[3])
    else:
        print('未知命令')
