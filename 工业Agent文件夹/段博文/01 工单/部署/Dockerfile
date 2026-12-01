# 工业诊断 Agent Mock 服务镜像
# 三个服务共用同一镜像，通过 SERVICE_MODULE / SERVICE_PORT 环境变量参数化启动
FROM python:3.12-slim

LABEL maintainer="工业设备故障智能诊断 Agent 工单01"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    SERVICE_MODULE=scada_connector.mock_server \
    SERVICE_PORT=18080

WORKDIR /app

# 依赖层单独缓存，改代码不触发重装
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 业务代码（compose 中会再用 volume 挂载覆盖，便于本地热改）
COPY . /app

# 健康检查用标准库实现，避免额外安装 curl
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ['SERVICE_PORT'], timeout=2)"

EXPOSE 18080

# 参数化启动：docker run -e SERVICE_MODULE=erp_eam_mock.erp_server -e SERVICE_PORT=18081 ...
CMD ["sh", "-c", "uvicorn ${SERVICE_MODULE}:app --host 0.0.0.0 --port ${SERVICE_PORT} --log-level info"]
