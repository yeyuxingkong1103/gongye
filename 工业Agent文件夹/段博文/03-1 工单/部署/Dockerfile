# 03-1 工业多模态知识工程平台（单阶段构建）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    KB_STORE_MODE=service \
    KB_DATA_DIR=/app/data

WORKDIR /app

# 中文字体与编译依赖：PyMuPDF / pandas 的 wheel 已包含二进制，仅保留字体用于中文渲染
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-cjk curl tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY 研发/代码/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

COPY 研发/代码 /app

# 首次启动若没有索引，先跑一遍流水线；随后启动 API
CMD ["sh", "-c", "python -c \"import pathlib,sys; sys.exit(0 if pathlib.Path('/app/data/index/parent_child/manifest.json').exists() else 1)\" || python run.py; uvicorn kb_engine.api.app:app --host 0.0.0.0 --port 8031"]
