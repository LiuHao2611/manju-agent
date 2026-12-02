@echo off
cd /d "D:\AI\ComfyUI-aki-v3.2\ComfyUI"
"D:\AI\ComfyUI-aki-v3.2\python\python.exe" main.py --force-fp32 --port 8188 > "d:\AI\manju_agent\_verify_out\comfy.log" 2>&1
exit /b %errorlevel%
