# ============================================================
# 工业设备故障智能诊断与工单管理 Agent —— 业务后端镜像
# 基础镜像：Python 3.11-slim
# 说明：
#   1. 本镜像只打包 FastAPI 业务后端（工单03产出代码）。
#   2. vLLM 模型服务请使用官方镜像单独部署，见
#      《01-私有化推理与模型选型矩阵.md》；切勿把模型权重大文件打进本镜像。
#   3. 镜像内不含任何明文密钥，密钥一律通过环境变量 / .env 注入。
# ============================================================
FROM python:3.11-slim

LABEL org.opencontainers.image.title="agent-diag-api" \
      org.opencontainers.image.description="Industrial fault diagnosis and work-order Agent API"

# 固定时区、禁止 pyc、日志不缓冲（便于容器日志采集）
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# pymupdf 在 slim 镜像中需要少量系统库；不安装 curl，健康检查用 python 标准库
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# 先只复制依赖清单并安装，充分利用 Docker 构建层缓存
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 复制业务代码（生产构建前确认工作区无 .env、无密钥、无临时产物）
COPY . /app

# 以非 root 用户运行，降低容器逃逸风险
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# 健康检查：依赖 /health 端点（轻量实现中若未实现，可改为 python -c "import main"）
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"

# 入口：若实际入口文件不同（例如 app.main:app），请同步修改此处与 healthcheck
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
