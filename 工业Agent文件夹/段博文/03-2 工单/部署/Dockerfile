# 03-2 工业混合检索与知识图谱增强引擎（单阶段构建）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    RAG_DATA_DIR=/app/data \
    RAG_EMBEDDING_BACKEND=hash \
    RAG_EMBEDDING_DIM=1024

WORKDIR /app

# 中文字体与健康检查依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-cjk curl tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY 研发/代码/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

COPY 研发/代码 /app

EXPOSE 8032

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8032/api/health || exit 1

# 知识快照随镜像一起打包，启动即可服务；离线评测通过 docker exec 运行 python run_eval.py
CMD ["uvicorn", "retrieval_engine.api.app:app", "--host", "0.0.0.0", "--port", "8032"]
