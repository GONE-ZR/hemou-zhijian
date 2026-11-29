@echo off
setlocal
cd /d "%~dp0"
chcp 936 >nul
title 禾眸智鉴 - 数据网关（IVS -> MQTT）

rem ============================================================
rem  IVS 仿真平台 -> 数据网关 -> MQTT -> 后台
rem  编码：GBK（与 启动一屏总览.bat 一致，否则控制台会乱码）
rem ============================================================

set "GW_DIR=%~dp0gateway"
set "GW_PY=python"
set "GW_SCRIPT=%GW_DIR%\edge_gateway.py"

if not exist "%GW_SCRIPT%" (
  set "MSG=[!] 找不到网关脚本："
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
  set "MSG=    %GW_SCRIPT%"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
  pause
  exit /b 1
)

rem 已经在跑就不重复启动
powershell -NoProfile -Command "$c = Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*edge_gateway.py*' }; if ($c) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
  set "MSG=[i] 数据网关已经在运行，无需重复启动"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"
  exit /b 0
)

rem 端口：优先 data\ivs_port.json
set "IVS_PORT=4000"
if exist "data\ivs_port.json" (
  for /f "usebackq delims=" %%P in (`python -c "import json;print(int(json.load(open('data/ivs_port.json',encoding='utf-8')).get('ivs_port') or 4000))" 2^>nul`) do set "IVS_PORT=%%P"
)

rem IP：优先 gateway\runtime_config.json（IVS 可能绑到 Wi-Fi 或其它网卡）
set "IVS_IP=192.168.56.1"
if exist "gateway\runtime_config.json" (
  for /f "usebackq delims=" %%P in (`python -c "import json;print(json.load(open('gateway/runtime_config.json',encoding='utf-8')).get('ivs_ip') or '192.168.56.1')" 2^>nul`) do set "IVS_IP=%%P"
)

rem 连通性检测：用配置里的 IVS_IP/IVS_PORT（以前写死 192.168.56.1，网卡一变就误报）
python -c "import socket,sys,os; ip=os.environ.get('IVS_IP','192.168.56.1'); p=int(os.environ.get('IVS_PORT','4000')); s=socket.socket(); s.settimeout(1.5); sys.exit(0 if s.connect_ex((ip,p))==0 else 1)"
if errorlevel 1 (
  set "MSG=[!] 连不上 IVS %IVS_IP%:%IVS_PORT%"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Red"
  set "MSG=    请确认 IVS 仿真平台已启动，且画布【新建实验台.ivms】的端口与这里一致；"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
  set "MSG=    若端口不同：改 data\ivs_port.json 的 ivs_port；若 IP 变了：改 gateway\runtime_config.json 的 ivs_ip。"
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
  echo.
  set MSG=    也可手动运行： "%GW_PY%" "%GW_SCRIPT%" --ivs-ip %IVS_IP% --ivs-port %IVS_PORT%
  powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
  pause
  exit /b 1
)

set "MSG=[+] 正在启动数据网关：IVS %IVS_IP%:%IVS_PORT%  ->  MQTT 127.0.0.1:1883"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"
powershell -NoProfile -Command "Start-Process -FilePath '%GW_PY%' -ArgumentList @('%GW_SCRIPT%','--ivs-ip','%IVS_IP%','--ivs-port','%IVS_PORT%','--mqtt-host','127.0.0.1','--mqtt-port','1883') -WorkingDirectory '%GW_DIR%' -WindowStyle Hidden -RedirectStandardOutput '%~dp0data\gateway.out.log' -RedirectStandardError '%~dp0data\gateway.log'"

ping -n 5 127.0.0.1 >nul
set "MSG=[i] 网关已启动，约 3~5 秒后数据才会出现在页面上"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"
set "MSG=    查看日志：data\gateway.log"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Yellow"
exit /b 0
