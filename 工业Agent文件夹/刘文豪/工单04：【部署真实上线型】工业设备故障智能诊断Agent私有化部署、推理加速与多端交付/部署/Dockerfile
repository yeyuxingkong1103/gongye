# 工单8 API 网关镜像（多阶段可选，此处保持简洁）
FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

# 系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# 依赖（锁定版本）
COPY 工单8_私有化部署与推理加速/部署/requirements.txt /app/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/requirements.txt

# 应用代码
COPY farmind /app/farmind
COPY 工单1_产业认知与架构规格 /app/工单1_产业认知与架构规格
COPY 工单4_多模态知识工程 /app/工单4_多模态知识工程
COPY 工单5_混合检索与图谱增强 /app/工单5_混合检索与图谱增强
COPY 工单6_故障诊断Agent /app/工单6_故障诊断Agent
COPY 工单7_智能工单与ERP_EAM闭环 /app/工单7_智能工单与ERP_EAM闭环
COPY 工单8_私有化部署与推理加速 /app/工单8_私有化部署与推理加速

EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -f http://localhost:8100/health || exit 1

CMD ["uvicorn", "工单8_私有化部署与推理加速.研发.src.gateway:app", \
     "--host", "0.0.0.0", "--port", "8100"]
