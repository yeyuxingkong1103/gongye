@echo off
chcp 65001 >nul
title 工单03-1 - 一键关闭前后端
set PORT=8010
set FOUND=0

for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT%" ^| findstr "LISTENING"') do (
  echo 正在结束进程 PID=%%a（端口 %PORT%）...
  taskkill /f /pid %%a >nul 2>&1
  set FOUND=1
)

if "%FOUND%"=="0" (
  echo [提示] 端口 %PORT% 未发现运行中的服务。
) else (
  echo 已关闭后端与前端服务。
)
timeout /t 2 >nul
