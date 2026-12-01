#!/usr/bin/env bash
# Scada-LTS 一键安装脚本（Linux / Docker）
# 适用：Ubuntu 22.04+，已安装 Docker Engine 与 Docker Compose v2
# 用法：sudo bash install_scada_lts.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/scada-lts}"
HTTP_PORT="${HTTP_PORT:-8080}"
MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-root}"

echo "[1/6] 检查 Docker 环境"
if ! command -v docker >/dev/null 2>&1; then
  echo "未检测到 docker，请先安装 Docker Engine：https://docs.docker.com/engine/install/"
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "未检测到 docker compose v2，请安装 docker-compose-plugin"
  exit 1
fi

echo "[2/6] 创建部署目录 $APP_DIR"
mkdir -p "$APP_DIR/data/mysql"
cd "$APP_DIR"

echo "[3/6] 生成 docker-compose.yml"
cat > docker-compose.yml <<EOF
version: "3"
services:
  database:
    container_name: scada-mysql
    image: mysql/mysql-server:5.7
    environment:
      - MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASSWORD}
      - MYSQL_DATABASE=scadalts
    volumes:
      - ./data/mysql:/var/lib/mysql
    restart: unless-stopped

  scadalts:
    container_name: scada-lts
    image: scadalts/scadalts:latest
    ports:
      - "${HTTP_PORT}:8080"
    depends_on:
      - database
    links:
      - database:database
    restart: unless-stopped
EOF

echo "[4/6] 拉取镜像并启动"
docker compose pull
docker compose up -d

echo "[5/6] 等待服务就绪（最多 180 秒）"
for i in $(seq 1 36); do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:${HTTP_PORT}/Scada-LTS/" || true)
  if [ "$code" = "200" ] || [ "$code" = "302" ]; then
    echo "Scada-LTS 已就绪：http://localhost:${HTTP_PORT}/Scada-LTS/"
    break
  fi
  echo "  等待中... (${i}/36, HTTP ${code})"
  sleep 5
done

echo "[6/6] 部署完成"
echo "访问地址：http://localhost:${HTTP_PORT}/Scada-LTS/"
echo "默认账号：admin / admin"
echo "数据目录：${APP_DIR}/data/mysql"
