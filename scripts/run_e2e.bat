@echo off
"D:\AI\manju_agent\server\.venv\Scripts\python.exe" -u "d:/AI/manju_agent/e2e_business_flow.py" > "d:/AI/manju_agent/_verify_out/e2e.log" 2>&1
exit /b %errorlevel%
