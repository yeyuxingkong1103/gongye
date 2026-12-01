# 工单04 FastAPI 业务后端镜像；基础镜像固定版本，锁定依赖。
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="industrial-agent-api" \
      org.opencontainers.image.version="v1.0.0-gf2bfbd4"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --trusted-host pypi.tuna.tsinghua.edu.cn \
    -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt

COPY ../coding/ /app/coding/
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/healthz')"

CMD ["uvicorn", "coding.wo4_api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "8"]
