@echo off
setlocal
cd /d "%~dp0"
title 禾眸智鉴 - 重启后台

set "PORT=5001"
for /f "usebackq delims=" %%P in (`python -c "import json;print(json.load(open('config.json',encoding='utf-8'))['server']['port'])" 2^>nul`) do set "PORT=%%P"

set "MSG=[i] 正在清理占用 %PORT% 端口的旧实例（只动 python 进程）..."
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
set "N=0"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /C:":%PORT%" ^| findstr /C:"LISTENING"') do call :kill %%P

if exist "data\server.pid" del /q "data\server.pid" >nul 2>&1
set "MSG=[i] 清理完成（%N% 个），重新启动服务..."
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
ping -n 2 127.0.0.1 >nul
call "%~dp0打开后台.bat"
exit /b 0

:kill
if "%~1"=="" exit /b 0
tasklist /FI "PID eq %~1" /NH 2>nul | findstr /I "python" >nul
if errorlevel 1 exit /b 0
set "MSG=    - kill PID %~1"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
taskkill /F /PID %~1 >nul 2>&1
set /a N+=1
exit /b 0

