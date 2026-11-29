@echo off
setlocal
cd /d "%~dp0"
title 禾眸智鉴 · 一屏总览（一键启动）

set "PAGE=%~dp0web\总览-单页版.html"
set "PORT=5001"
for /f "usebackq delims=" %%P in (`python -c "import json;print(json.load(open('config.json',encoding='utf-8'))['server']['port'])" 2^>nul`) do set "PORT=%%P"
set "URL=http://127.0.0.1:%PORT%/"

echo ============================================================
echo   禾眸智鉴 · 一屏总览   一键启动
echo   MQTT -^> 后台 -^> 数据链路 -^> IVS 网关 -^> 打开单页版
echo ============================================================

rem ---------- [0/4] Mosquitto ----------
sc query mosquitto 2>nul | findstr /C:"RUNNING" >nul
if not errorlevel 1 (
  echo [0/4] Mosquitto 已在运行，跳过
  goto mqtt_done
)
echo [0/4] 正在拉起 Mosquitto（如弹 UAC 请点是）...
powershell -NoProfile -Command "Start-Process -FilePath 'net' -ArgumentList 'start','mosquitto' -Verb RunAs -WindowStyle Hidden"
set /a MQTTRETRY=0
:mqtt_wait
ping -n 2 127.0.0.1 >nul
sc query mosquitto 2>nul | findstr /C:"RUNNING" >nul
if not errorlevel 1 (
  echo [OK] Mosquitto 已启动，1883 端口
  goto mqtt_done
)
set /a MQTTRETRY+=1
if %MQTTRETRY% lss 8 goto mqtt_wait
echo [!] Mosquitto 仍未启动，请手动在服务里启动 mosquitto
:mqtt_done

rem ---------- [1/4] 后台 ----------
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { if ((Invoke-WebRequest -Uri '%URL%api/health' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { exit 0 } exit 1 } catch { exit 1 }"
if not errorlevel 1 (
  echo [1/4] 后台已在运行   %URL%
) else (
  echo [1/4] 正在启动后台，首次加载模型约 5-15 秒...
  set "HEMOU_NO_BROWSER=1"
  start "禾眸智鉴 服务端" /min python -X utf8 app.py
)

rem ---------- [2/4] MQTT 数据链路 ----------
echo [2/4] 启动 MQTT 数据链路（翻译桥）
call "%~dp0启动数据链路.bat" >nul 2>&1

rem ---------- [3/4] IVS 数据网关 ----------
echo [3/4] 检查并启动 IVS 数据网关
call "%~dp0启动数据网关.bat" <nul

rem ---------- [4/4] 打开一屏总览 ----------
echo [4/4] 等待后台就绪后打开一屏总览...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='%URL%api/health'; for ($i=0; $i -lt 45; $i++) { try { if ((Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Milliseconds 1000 }; exit 1"
if errorlevel 1 echo [!] 后台 45 秒内没就绪，仍会打开页面（这时显示的是内置快照）
start "" "%PAGE%"
echo [OK] 已打开 %PAGE%
ping -n 2 127.0.0.1 >nul
exit /b 0
