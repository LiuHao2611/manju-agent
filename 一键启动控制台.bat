@echo off
chcp 65001 >nul
title QQ官方机器人控制台 启动器
cd /d D:\AI\manju_agent

echo ============================================
echo   QQ官方机器人 生产控制台 启动器
echo   端口: 8099 (主页面) / 8097 (日志控制台)
echo ============================================
echo.

rem 检查 8099 是否已在运行
netstat -ano | findstr ":8099" | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [提示] 8099 已在运行，无需重复启动。
    goto :verify
)

echo [启动] web_app.py ...
start "manju_webapp" /min D:\AI\manju_agent\server\.venv\Scripts\python.exe web_app.py
timeout /t 8 /nobreak >nul

:verify
echo.
echo [验证] 服务状态:
netstat -ano | findstr ":8099" | findstr "LISTENING"
netstat -ano | findstr ":8097" | findstr "LISTENING"

echo.
echo [验证] 日志链路:
powershell -NoProfile -Command "try { $j = Invoke-WebRequest -Uri 'http://127.0.0.1:8097/api/logs?limit=3' -TimeoutSec 15 -UseBasicParsing | ConvertFrom-Json; Write-Output ('  条目数: ' + $j.list.Count); Write-Output ('  通道: ' + $j.debug.via); if ($j.list.Count -gt 0) { Write-Output '  结果: PASS' } else { Write-Output '  结果: FAIL (日志为空)' } } catch { Write-Output ('  结果: FAIL - ' + $_.Exception.Message) }"

echo.
echo 完成。打开 http://127.0.0.1:8099/qq-official 查看。
echo 此窗口可以关闭（服务已在后台独立运行）。
pause
