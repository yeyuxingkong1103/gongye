# 工单05 质量平台镜像
# 构建上下文必须是“工业Agent工单成品”目录（同时包含 04 与 05）：
#   docker build -f "05 工单/部署/Dockerfile" -t industrial-agent-quality:1.0.0 .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    AGENT_DB_PATH=/app/data/agent_quality.db \
    AGENT_TRACE_DIR=/app/data/traces \
    LLM_MODE=offline \
    SCADA_MODE=mock \
    ERP_MODE=mock \
    EAM_MODE=mock \
    VECTOR_BACKEND=tfidf \
    NEO4J_URI= \
    QUALITY_BACKEND_DIR=/app/backend \
    QUALITY_KB_DIR=/app/backend/data/kb \
    QUALITY_HOST=0.0.0.0 \
    QUALITY_PORT=8038

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY ["05 工单/研发/代码/quality/requirements.txt", "/app/quality/requirements.txt"]
RUN pip install --no-cache-dir -r /app/quality/requirements.txt

COPY ["04 工单/研发/代码/backend", "/app/backend"]
COPY ["05 工单/研发/代码/quality", "/app/quality"]

WORKDIR /app/quality
RUN mkdir -p /app/data/traces /app/data/reports /app/data/badcases /app/data/golden

EXPOSE 8038
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8038/api/health || exit 1

CMD ["python", "run.py", "--host", "0.0.0.0", "--port", "8038"]
