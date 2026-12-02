@echo off
cd /d "D:\AI\manju_agent\server"
"D:\AI\manju_agent\server\.venv\Scripts\python.exe" main.py > "d:\AI\manju_agent\_verify_out\backend_run.log" 2>&1
exit /b %errorlevel%
