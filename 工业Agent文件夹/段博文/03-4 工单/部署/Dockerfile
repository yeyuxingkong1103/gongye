# 03-4 智能工单管理 Agent（开发态 SQLite / 内存 / JSON，生产可切 MySQL/Redis/MongoDB）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    APP_PORT=8024 \
    ERP_TIMEOUT_MS=1000 \
    EAM_MAX_RETRY=3

RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-cjk curl tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /code
COPY 研发/代码 /code

RUN pip install --no-cache-dir -r /code/backend/requirements.txt \
        -i https://pypi.tuna.tsinghua.edu.cn/simple

WORKDIR /code/backend
EXPOSE 8024

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8024/api/v1/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8024"]
