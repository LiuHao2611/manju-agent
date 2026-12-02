import os, glob
# find the generated mp4
name = 'task_loc1789391318b2ac60.mp4'
hits = []
for root, dirs, files in os.walk('.'):
    if '.git' in root or 'node_modules' in root or '.venv' in root: continue
    for f in files:
        if f == name:
            hits.append(os.path.join(root, f))
print('HITS:', hits)
for h in hits:
    print('SIZE:', os.path.getsize(h), h)
