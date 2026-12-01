# =============================================================================
# 工业诊断 Agent API 镜像（CPU 版；GPU 推理请使用 vLLM 独立镜像）
# 构建：docker build -f deploy/Dockerfile -t ia-agent:1.0 .
# =============================================================================
FROM python:3.10-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_OFFLINE=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 系统依赖：faiss / sentence-transformers 运行所需
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl libgomp1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY configs ./configs
COPY src ./src
COPY app_mvp_debugger.py ./
COPY eval ./eval
COPY deploy ./deploy
COPY data ./data

# 非 root 运行
RUN useradd -m -u 1000 iauser && mkdir -p storage logs && chown -R iauser:iauser /app
USER iauser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["python", "-m", "uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
