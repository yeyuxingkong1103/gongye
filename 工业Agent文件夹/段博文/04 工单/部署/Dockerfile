# 工单04 后端镜像：Python 3.12 + FastAPI + 离线检索/推理降级能力
# 构建上下文为「04 工单」目录：
#   docker build -f 部署/Dockerfile -t industrial-agent-api:1.0.0 .
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# curl 用于 HEALTHCHECK；tzdata 保证日志时间为本地时间
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY 研发/代码/backend/requirements.txt /app/requirements.txt
# 内网/离线环境优先使用本地 wheel：见 部署/部署手册.md 第 7 章（离线部署）
RUN pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt

COPY 研发/代码/backend /app/backend
COPY 研发/代码/frontend /app/frontend

WORKDIR /app/backend
ENV AGENT_HOST=0.0.0.0 \
    AGENT_PORT=8034 \
    AGENT_DEPLOY_MODE=docker \
    DATA_DIR=/data

# 数据卷：SQLite、Trace、知识库镜像、上传与备份
VOLUME ["/data"]
EXPOSE 8034

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8034/health || exit 1

# 4 worker：体检发现 4 worker 可支撑 50 并发 0 错误（详见 优化/压测报告.md）
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8034", "--workers", "4"]
