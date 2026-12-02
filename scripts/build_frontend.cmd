@echo off
rem 一键前端构建（FS-01/03 合规 wrapper）— 调 scripts/build_frontend.sh 等价步骤
set ROOT=D:\AI\manju_agent
set TMP_VITE=%ROOT%\.tmp\vite
if not exist "%TMP_VITE%" mkdir "%TMP_VITE%"
set TMPDIR=%TMP_VITE%
set TEMP=%TMP_VITE%
set TMP=%TMP_VITE%
set VITE_CACHE_DIR=%TMP_VITE%\vite-cache
set ESBUILD_TMPDIR=%TMP_VITE%
cd /d "%ROOT%"
echo [build_frontend.cmd] TMPDIR=%TMPDIR%
echo [build_frontend.cmd] running vite build
call node_modules\.bin\vite.cmd build
set RC=%ERRORLEVEL%
rem 清理
if exist "%TMP_VITE%" rd /s /q "%TMP_VITE%" 2>nul
echo [build_frontend.cmd] cleanup OK
exit /b %RC%