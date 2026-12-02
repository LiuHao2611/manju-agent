@echo off
set MANJU_DB_PATH=D:\AI\manju_agent\server\_work_snapshot.db
cd /d D:\AI\manju_agent\server
"D:\AI\manju_agent\server\.venv\Scripts\python.exe" main.py >> "D:\AI\manju_agent\run\backend.out" 2>> "D:\AI\manju_agent\run\backend.err"
