@echo off
setlocal
cd /d "%~dp0"
title 禾眸智鉴 · 后台启动器

rem 端口以 config.json 的 server.port 为准（读不到就用 5001）
set "PORT=5001"
for /f "usebackq delims=" %%P in (`python -c "import json;print(json.load(open('config.json',encoding='utf-8'))['server']['port'])" 2^>nul`) do set "PORT=%%P"
set "URL=http://127.0.0.1:%PORT%/"

rem ========== 1. 服务已在运行？直接开浏览器，绝不重复启动 ==========
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { if ((Invoke-WebRequest -Uri '%URL%api/health' -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { exit 0 } exit 1 } catch { exit 1 }"
if not errorlevel 1 (
  set "MSG=[i] 后台已经在运行，正在打开看板 %URL%"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"
  start "" "%~dp0web\总览-单页版.html"
  ping -n 2 127.0.0.1 >nul
  exit /b 0
)

rem ========== 2. 启动唯一实例（浏览器由本脚本在服务就绪后打开）==========
set "MSG=[+] 正在启动后台，首次加载 YOLO 模型约 5-15 秒，请稍候..."
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
set "HEMOU_NO_BROWSER=1"
start "禾眸智鉴 服务端" /min python -X utf8 app.py

rem ========== 3. 等 /api/health 真正可用，再开浏览器 ==========
powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='%URL%api/health'; for ($i=0; $i -lt 45; $i++) { try { if ((Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Milliseconds 1000 }; exit 1"
if not errorlevel 1 (
  set "MSG=[+] 服务已就绪，打开看板 %URL%"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"
  start "" "%~dp0web\总览-单页版.html"
  ping -n 2 127.0.0.1 >nul
  exit /b 0
)

rem ========== 4. 起不来：给出能立刻照做的排查提示 ==========
echo.
set "MSG=[!] 45 秒内没连上 %URL%"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
netstat -ano | findstr /C:":%PORT%" | findstr /C:"LISTENING" >nul
if not errorlevel 1 (
  set "MSG=    端口 %PORT% 被占着但服务没响应（多半是之前多开的旧实例卡住了）。"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
  set "MSG=    请运行本目录的「重启后台.bat」，它会先清掉旧实例再启动。"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
) else (
  set "MSG=    服务没起来。请查看 data\backend.log 最后几行；依赖缺失时先执行："
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
  set "MSG=        python -m pip install -r requirements.txt"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
)
echo.
pause
exit /b 1

