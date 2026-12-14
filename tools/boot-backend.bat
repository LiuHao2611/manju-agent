@echo off
rem 由 Windows 任务计划调用：进程归调度器管，不随任何终端/会话退出。
set MANJU_DB_PATH=D:\AI\manju_agent\server\_work_snapshot.db
set MANJU_LOG_DIR=D:\AI\manju_agent\logs
cd /d D:\AI\manju_agent\server
D:\AI\manju_agent\server\.venv\Scripts\python.exe main.py
