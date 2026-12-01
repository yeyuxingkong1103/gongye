#!/usr/bin/env bash
# 工单04 离线部署：无外网时从 offline/images/*.tar 导入镜像后启动
# 准备离线包（有网机器执行）：
#   docker save -o offline/images/agent-api.tar industrial-agent-api:1.0.0
#   docker save -o offline/images/nginx.tar nginx:1.27-alpine   ... 其余基础镜像同理
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/3] 导入离线镜像"
shopt -s nullglob
for f in offline/images/*.tar; do
  echo "  load $f"
  docker load -i "$f"
done
shopt -u nullglob

echo "[2/3] 导入离线 Python wheel（可选，构建阶段使用）"
if [ -d offline/wheels ]; then
  echo "  wheels: $(ls offline/wheels | wc -l) 个，构建时请改用 --no-index --find-links"
fi

echo "[3/3] 启动"
./start.sh
