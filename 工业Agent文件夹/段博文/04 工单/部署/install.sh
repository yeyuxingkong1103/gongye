#!/usr/bin/env bash
# 工单04 安装脚本：检查依赖、准备目录与配置、构建镜像并启动
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/6] 检查 Docker 与 Compose"
command -v docker >/dev/null 2>&1 || { echo "未安装 Docker，请先安装 Docker Engine 24+"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "未安装 docker compose v2"; exit 1; }

echo "[2/6] 准备目录"
mkdir -p logs logs/nginx logs/otel backups certs models offline

echo "[3/6] 准备配置"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "已生成 .env，请修改 JWT_SECRET 与各中间件口令后再启动（当前为模板值）"
fi
# 统一换行，避免 Windows 编辑后 CRLF 导致容器内脚本报错
sed -i 's/\r$//' ./*.sh 2>/dev/null || true

echo "[4/6] 构建应用镜像"
docker compose build agent-api

echo "[5/6] 启动基础服务（不含 GPU profile）"
docker compose up -d nginx agent-api redis mysql neo4j etcd minio milvus prometheus grafana otel-collector

echo "[6/6] 等待健康检查"
for i in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:8034/health >/dev/null 2>&1; then
    echo "服务已就绪：http://127.0.0.1:8034/console/"
    echo "如需启用 GPU 双模型：docker compose --profile gpu up -d vllm-center vllm-edge"
    exit 0
  fi
  sleep 3
done
echo "健康检查超时，请查看：docker compose logs agent-api"; exit 1
