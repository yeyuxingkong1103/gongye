@echo off
chcp 65001 >nul
title 工单03-0 - 一键启动前后端
set "RT=%~dp0..\..\工单04\5-部署\runtime"
cd /d "%RT%"

set PORT=8010
set PYTHONPATH=%CD%\src
if not exist ".venv\Scripts\python.exe" (
  echo [错误] 未找到虚拟环境，请先运行：一键启动环境.bat
  pause
  exit /b 1
)

netstat -ano | findstr ":%PORT%" | findstr "LISTENING" >nul
if errorlevel 1 (
  echo [1/2] 启动 FastAPI 后端（端口 %PORT%）...
  start "工单03-0-后端" cmd /k ""%CD%\.venv\Scripts\python.exe" -m uvicorn apps.api.main:app --host 0.0.0.0 --port %PORT%"
  timeout /t 10 >nul
) else (
  echo [1/2] 服务已在运行，直接复用
)

echo [2/2] 打开 工单03-0 前端页面...
start "" "http://127.0.0.1:%PORT%/wo030/"

echo.
echo 页面   http://127.0.0.1:%PORT%/wo030/
echo 接口   http://127.0.0.1:%PORT%/docs
pause
