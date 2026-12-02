import os, re, sys

DIST = r"D:\AI\manju_agent\frontend\dist"
ASSETS = os.path.join(DIST, "assets")

def refs_of(text):
    return set(re.findall(r"[A-Za-z0-9._-]+\.(?:js|css|jpg|png|svg|woff2?)", text))

index_path = os.path.join(DIST, "index.html")
keep = set()
queue = [index_path]
seen = set()
while queue:
    p = queue.pop()
    if p in seen or not os.path.isfile(p):
        continue
    seen.add(p)
    try:
        text = open(p, encoding="utf-8", errors="ignore").read()
    except OSError:
        continue
    for name in refs_of(text):
        fp = os.path.join(ASSETS, name)
        if os.path.isfile(fp) and name not in keep:
            keep.add(name)
            if name.endswith((".js", ".css")):
                queue.append(fp)

all_files = set(os.listdir(ASSETS))
dead = sorted(all_files - keep)
freed = 0
for name in dead:
    fp = os.path.join(ASSETS, name)
    try:
        freed += os.path.getsize(fp)
        os.remove(fp)
    except OSError as e:
        print("SKIP", name, e)
print(f"kept {len(keep & all_files)} live assets, removed {len(dead)} stale, freed {freed/1024/1024:.1f} MB")
print("index.html refs:", sorted(refs_of(open(index_path, encoding='utf-8', errors='ignore').read())))
sys.exit(0)
