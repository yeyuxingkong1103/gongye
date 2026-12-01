@echo off
REM ============================================================
REM 工单02 一键复现（Windows CMD）
REM 用法：run_mvp_pipeline.cmd  [--kb-root <知识库根目录>]
REM ============================================================
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

echo [1/6] 离线建库（挂载 -> 固定切块 -> 1024 维向量 -> HNSW+COSINE）
python -m app.ingest || goto :error

echo [2/6] 构建 100 条黄金测试集（含实体/备件可落地校验）
python -m app.build_golden || goto :error

echo [3/6] 批量压测 + 缺陷自动归类
python -m app.eval_mvp_pipeline || goto :error

echo [4/6] Badcase 自动抓包（>=20 条）+ 导出排雷档案
python -m app.replay_badcases || goto :error

echo [5/6] 基线口径校准
python -m app.calibrate_baseline || goto :error

echo [6/6] 全链路验收自检
python validate_mvp.py || goto :error

echo.
echo ============================================================
echo  全部完成。查看 deliverables\05_MVP最小闭环\acceptance_report.txt
echo  启动白盒工作台： streamlit run app_mvp_debugger.py
echo ============================================================
exit /b 0

:error
echo.
echo [ERROR] 上一步失败，请检查输出。
exit /b 1
