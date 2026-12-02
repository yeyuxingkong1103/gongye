@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\xiaoyi\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
echo 正在启动工业设备故障智能诊断与工单管理 Agent 前端...
"%PY%" "启动全部前端.py"
echo.
echo 启动完成。浏览器未自动打开时，请手动双击 部署\启动前端\总入口.html
pause
