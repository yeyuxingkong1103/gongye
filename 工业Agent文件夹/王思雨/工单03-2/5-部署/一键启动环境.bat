@echo off
chcp 65001 >nul
title 工单03-2 - 一键启动环境
cd /d "%~dp0..\..\工单04\5-部署\runtime"

echo ============================================
echo  工单03-2 环境检查与依赖安装
echo ============================================

where python >nul 2>&1
if errorlevel 1 (
  echo [错误] 未检测到 Python，请先安装 Python 3.11+
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/2] 创建虚拟环境 .venv ...
  python -m venv .venv
)

echo [2/2] 安装/校验依赖 ...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo [错误] 依赖安装失败，请检查网络或使用内网镜像源
  pause
  exit /b 1
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [提示] 已生成 .env，请填写 DEEPSEEK_API_KEY；不填则自动使用 Mock LLM
)

echo.
echo 环境就绪。下一步运行：一键启动前后端.bat
pause
