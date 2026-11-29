@echo off
rem 一键启动 禾眸数据链路翻译桥（IVS网关 hemou/field01  <->  禾眸后台 testtopic/farm）
rem 前提：IVS 仿真平台已打开工程并「开始运行」；Mosquitto 在跑
rem 数据网关在本目录 gateway\，由 启动数据网关.bat 拉起
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name like 'python%%'\" | Where-Object { $_.CommandLine -match 'hemou_link' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

powershell -NoProfile -Command "Start-Process -FilePath 'python' -ArgumentList 'hemou_link.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden"
set "MSG=[OK] 翻译桥已后台启动，日志: data\link.log"
powershell -NoProfile -Command "Write-Host $env:MSG -ForegroundColor Green"

