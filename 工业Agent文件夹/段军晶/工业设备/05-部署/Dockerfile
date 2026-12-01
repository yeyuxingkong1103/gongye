# =============================================================================
# 工业设备故障智能诊断 Agent - 生产镜像
# 构建：docker build -t industrial-agent:1.0.0 -f 05-部署/Dockerfile .
# =============================================================================
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    APP_HOME=/app

WORKDIR /app

# 时区与基础工具
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata curl \
    && ln -snf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 仅复制运行所需内容
COPY 02-研发/app /app/02-研发/app
COPY 02-研发/frontend /app/02-研发/frontend
COPY 02-研发/data/knowledge_base /app/02-研发/data/knowledge_base
COPY 02-研发/scripts /app/02-研发/scripts

# 运行时数据挂载点（索引、工单、Trace）
RUN mkdir -p /app/02-研发/data/runtime
VOLUME ["/app/02-研发/data/runtime"]

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8010/api/health || exit 1

ENV PYTHONPATH=/app/02-研发
WORKDIR /app/02-研发
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "2"]
