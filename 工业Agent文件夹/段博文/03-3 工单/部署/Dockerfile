# 03-3 工业设备故障智能诊断 Agent（CPU 即可运行，离线推理）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    APP_PORT=8023 \
    LLM_MODE=offline \
    SCADA_MODE=mock

# 中文字体用于图表/前端渲染；curl 用于健康检查
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-cjk curl tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /code
COPY 研发/代码 /code

RUN pip install --no-cache-dir -r /code/backend/requirements.txt \
        -i https://pypi.tuna.tsinghua.edu.cn/simple

WORKDIR /code/backend
EXPOSE 8023

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8023/api/v1/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8023"]
