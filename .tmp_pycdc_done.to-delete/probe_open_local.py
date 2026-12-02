"""Probe 单独跑失败测试，看 AssertionError 详情。"""
import os, subprocess, sys
sys.stdout = sys.stdout  # 直接走默认
os.chdir(r'D:\AI\manju_agent\server')
r = subprocess.run(
    [r'.\.venv\Scripts\python.exe', '-m', 'pytest',
     'tests/test_open_local.py::test_open_local_finds_comfy_output_file_with_placeholder_prefix',
     '-v', '--tb=long', '-s'],
    capture_output=True, text=True, encoding='utf-8', errors='replace')
out = r.stdout + '\n[STDERR]\n' + r.stderr
# 取 AssertionError 附近
i = out.find('AssertionError')
if i < 0:
    i = out.find('FAILED')
print(out[max(0,i-200):i+800] if i >= 0 else out[-2000:])