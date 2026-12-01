@echo off
rem 统一入口：以 UTF-8 运行任意 Python 命令并落到指定日志，避免 PowerShell 重定向编码问题
rem 用法: run_py.cmd <工作目录> <日志文件> <python 文件或 -m 模块>
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~1"
shift
set LOG=%~1
shift
python -u %* > "%LOG%" 2>&1
echo EXIT=%ERRORLEVEL%
