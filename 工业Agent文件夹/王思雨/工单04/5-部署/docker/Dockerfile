# 工业设备故障智能诊断 Agent —— 应用镜像（FastAPI + LangGraph + 检索/诊断/工单）
# 工单04 任务2：容器化。模型权重（BGE / bge-reranker-large）通过 volume 挂载，不打入镜像。
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

# 系统依赖：torch/sentence-transformers 运行所需
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential git curl ca-certificates libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖（利用层缓存）
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# 拷贝源码与配置
COPY src/ ./src/
COPY apps/ ./apps/
COPY configs/ ./configs/
COPY scripts/ ./scripts/
COPY pyproject.toml .

ENV PYTHONPATH=/app/src

EXPOSE 8000

# 健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
