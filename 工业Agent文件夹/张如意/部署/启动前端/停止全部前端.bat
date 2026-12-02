@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\xiaoyi\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
echo 正在停止 8000 / 8501 / 8001 端口上的前端服务...
"%PY%" "停止全部前端.py"
pause
