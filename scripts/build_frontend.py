#!/usr/bin/env python3
# 前端构建运行器（绕过 broken bash shim）：
#   - 用 managed node 跑 vite build
#   - cwd 固定项目根，TMPDIR 指向 .tmp/vite（避免污染系统临时区）
# 用法：python scripts/build_frontend.py
import os, sys, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = r'C:\Users\L\.workbuddy\binaries\node\versions\22.22.2-3\node.exe'
VITE = os.path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
TMP = os.path.join(ROOT, '.tmp', 'vite')

os.makedirs(TMP, exist_ok=True)
env = dict(os.environ)
env['TMPDIR'] = TMP
env['TEMP'] = TMP
env['TMP'] = TMP

cmd = [NODE, VITE, 'build', '--config', os.path.join(ROOT, 'vite.config.js')]
print('[build] cwd =', ROOT)
print('[build] cmd =', ' '.join(cmd))
r = subprocess.run(cmd, cwd=ROOT, env=env)
sys.exit(r.returncode)
