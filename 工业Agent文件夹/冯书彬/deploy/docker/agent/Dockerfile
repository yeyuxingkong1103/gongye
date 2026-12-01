# 工单04 LangGraph Agent 服务镜像；与业务后端共享锁定的 Python 依赖。
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="industrial-agent-graph" \
      org.opencontainers.image.version="v1.0.0-gf2bfbd4"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --trusted-host pypi.tuna.tsinghua.edu.cn \
    -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt

COPY ../coding/ /app/coding/
EXPOSE 8100

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8100/healthz')"

CMD ["uvicorn", "coding.wo4_agent_service:app", "--host", "0.0.0.0", "--port", "8100"]
