# =============================================================================
# 工单04 应用镜像样本：FastAPI / LangGraph Agent 共用
# 生成参考：DeploymentOrchestrator.generate_dockerfile()
# 要点：多阶段构建、依赖锁定、非 root 运行、健康检查、无明文密钥
# =============================================================================
FROM python:3.11-slim AS builder

WORKDIR /app
COPY requirements.txt .
# 依赖版本必须精确锁定（==），禁止 latest 与宽松范围
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    ALLOW_EXTERNAL_API=false

# 仅拷贝已安装的依赖，减小镜像体积与攻击面
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY 02_研发/ ./app/
COPY configs/ ./configs/

# 非 root 用户运行，最小权限原则
RUN useradd -m -u 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

# 生产禁止 latest；实际 Tag 由 CI/CD 注入 v1.0.0-g<commit前7位>
CMD ["python", "/app/app_server.py"]
