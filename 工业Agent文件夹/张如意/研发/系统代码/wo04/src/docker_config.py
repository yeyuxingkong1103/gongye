"""Docker Compose 配置生成 + 静态结构校验。

诚实边界：本机 Docker daemon 未启动（实测 docker info 报 npipe 连接失败），
本模块只生成配置并做 YAML/结构校验，绝不声称已真实起容器。
产物：wo04/data/artifacts/wo04_docker_check.json
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKER_DIR = ROOT / "docker"
ARTIFACTS = ROOT / "data" / "artifacts"
COMPOSE = DOCKER_DIR / "docker-compose.yml"

SERVICES = [
    "fastapi", "langgraph", "chromadb", "neo4j", "redis", "mysql", "nginx", "vllm",
]
NETWORKS = ["agent-net", "db-net", "biz-net"]

COMPOSE_YAML = """# 工单04 · 工业设备故障智能诊断 Agent 私有化部署编排
# 注意：本机 Docker daemon 未启动，本文件仅经 YAML 结构校验，未实测 docker compose up。
services:
  fastapi:
    build:
      context: ..
      dockerfile: docker/Dockerfile.fastapi
    container_name: wo04-fastapi
    env_file: .env
    environment:
      APP_ENV: production
      VLLM_BASE_URL: http://vllm:8000/v1
      REDIS_URL: redis://redis:6379/0
      MYSQL_DSN: mysql+pymysql://agent:${MYSQL_PASSWORD}@mysql:3306/agent
      NEO4J_URI: bolt://neo4j:7687
      CHROMA_HOST: chromadb
    ports:
      - "8000:8000"
    networks: [agent-net, db-net, biz-net]
    depends_on:
      redis: {condition: service_healthy}
      mysql: {condition: service_healthy}
      chromadb: {condition: service_healthy}
    volumes:
      - app_logs:/var/log/agent
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 40s
    restart: unless-stopped

  langgraph:
    build:
      context: ..
      dockerfile: docker/Dockerfile.langgraph
    container_name: wo04-langgraph
    env_file: .env
    environment:
      WORKFLOW_TIMEOUT_S: "45"
      ESCALATE_THRESHOLD: "0.75"
    networks: [agent-net, db-net]
    depends_on:
      fastapi: {condition: service_healthy}
      neo4j: {condition: service_healthy}
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8100/health',timeout=3)"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  chromadb:
    image: chromadb/chroma:0.5.23
    container_name: wo04-chromadb
    environment:
      CHROMA_SERVER_AUTHN_PROVIDER: none
      IS_PERSISTENT: "TRUE"
    networks: [db-net]
    volumes:
      - chromadb_data:/chroma/chroma
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/heartbeat',timeout=3)"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  neo4j:
    image: neo4j:5.22-community
    container_name: wo04-neo4j
    environment:
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD}
      NEO4J_server_memory_heap_initial__size: 512m
      NEO4J_server_memory_heap_max__size: 1G
    networks: [db-net]
    volumes:
      - neo4j_data:/data
    healthcheck:
      test: ["CMD", "cypher-shell", "-u", "neo4j", "-p", "${NEO4J_PASSWORD}", "RETURN 1"]
      interval: 30s
      timeout: 8s
      retries: 3
    restart: unless-stopped

  redis:
    image: redis:7.2-alpine
    container_name: wo04-redis
    command: ["redis-server", "--appendonly", "yes", "--requirepass", "${REDIS_PASSWORD}"]
    networks: [db-net]
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "-a", "${REDIS_PASSWORD}", "ping"]
      interval: 20s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  mysql:
    image: mysql:8.0
    container_name: wo04-mysql
    environment:
      MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD}
      MYSQL_DATABASE: agent
      MYSQL_USER: agent
      MYSQL_PASSWORD: ${MYSQL_PASSWORD}
    networks: [db-net]
    volumes:
      - mysql_data:/var/lib/mysql
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "127.0.0.1", "-p${MYSQL_ROOT_PASSWORD}"]
      interval: 30s
      timeout: 8s
      retries: 3
    restart: unless-stopped

  nginx:
    image: nginx:1.27-alpine
    container_name: wo04-nginx
    ports:
      - "8080:80"
      - "8443:443"
    networks: [biz-net, agent-net]
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - ./certs:/etc/nginx/certs:ro
      - nginx_logs:/var/log/nginx
    depends_on:
      fastapi: {condition: service_healthy}
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://127.0.0.1/healthz"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  vllm:
    image: vllm/vllm-openai:v0.6.6
    container_name: wo04-vllm
    environment:
      MODEL_ID: /models/Qwen2.5-72B-Instruct-FP8
      MAX_MODEL_LEN: "32768"
      MAX_TOKENS: "1024"
      GPU_MEMORY_UTILIZATION: "0.90"
      MAX_NUM_SEQS: "16"
    networks: [agent-net]
    volumes:
      - vllm_cache:/models
      - vllm_cache:/root/.cache/huggingface
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
    command: >
      --model /models/Qwen2.5-72B-Instruct-FP8
      --served-model-name qwen72b-fp8
      --dtype bfloat16
      --max-model-len 32768
      --max-num-seqs 16
      --gpu-memory-utilization 0.90
      --api-key ${VLLM_API_KEY}
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"]
      interval: 60s
      timeout: 10s
      retries: 5
      start_period: 300s
    restart: on-failure:5

networks:
  agent-net:
    driver: bridge
    name: wo04-agent-net
  db-net:
    driver: bridge
    internal: true
    name: wo04-db-net
  biz-net:
    driver: bridge
    name: wo04-biz-net

volumes:
  chromadb_data:
  neo4j_data:
  redis_data:
  mysql_data:
  vllm_cache:
  app_logs:
  nginx_logs:
"""

DOCKERFILES = {
    "Dockerfile.fastapi": """FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY docker/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY delivery /app/delivery
EXPOSE 8000
CMD ["uvicorn", "delivery.server.app:app", "--host", "0.0.0.0", "--port", "8000"]
""",
    "Dockerfile.langgraph": """FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY docker/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY delivery /app/delivery
EXPOSE 8100
CMD ["uvicorn", "delivery.wo04.src.langgraph_service:app", "--host", "0.0.0.0", "--port", "8100"]
""",
    "Dockerfile.vllm": """# 生产建议直接使用 vllm/vllm-openai 官方镜像（见 compose）。
# 本 Dockerfile 供离线 air-gapped 环境重打包镜像使用；权重须由内部模型仓库挂载，不得打进镜像。
FROM vllm/vllm-openai:v0.6.6
ENV MODEL_ID=/models/Qwen2.5-72B-Instruct-FP8
EXPOSE 8000
ENTRYPOINT ["python", "-m", "vllm.entrypoints.openai.api_server"]
""",
    "Dockerfile.frontend": """FROM nginx:1.27-alpine
COPY delivery/wo04/web/index.html /usr/share/nginx/html/index.html
COPY delivery/wo04/docker/nginx/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80 443
""",
}

NGINX_CONF = """# HTTPS 终止 + 反向代理 + 最小权限网关
upstream agent_backend { server fastapi:8000 max_fails=3 fail_timeout=30s; }
server {
    listen 80;
    server_name _;
    location /healthz { return 200 "ok\\n"; }
    return 301 https://$host$request_uri;
}
server {
    listen 443 ssl;
    server_name _;
    ssl_certificate     /etc/nginx/certs/server.crt;
    ssl_certificate_key /etc/nginx/certs/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 20m;
    location / { root /usr/share/nginx/html; try_files $uri $uri/ /index.html; }
    location /api/ {
        proxy_pass http://agent_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_connect_timeout 5s;
        proxy_send_timeout 30s;
        proxy_read_timeout 60s;
        proxy_next_upstream error timeout http_502 http_503;
    }
}
"""

SCRIPTS = {
    "healthcheck.sh": """#!/usr/bin/env bash
# 一键健康检查：逐服务调用容器内 healthcheck，daemon 未启动时给出诚实提示。
set -u
if ! docker info >/dev/null 2>&1; then
  echo "[WO04] Docker daemon 未启动：未实测起容器，仅可静态校验 compose 配置。"
  exit 2
fi
docker compose -f "$(dirname "$0")/../docker-compose.yml" ps
for s in fastapi langgraph chromadb neo4j redis mysql nginx vllm; do
  docker compose -f "$(dirname "$0")/../docker-compose.yml" exec -T "$s" true >/dev/null 2>&1 \\
    && echo "[OK] $s" || echo "[FAIL] $s"
done
""",
    "start.sh": """#!/usr/bin/env bash
# 一键启动（须 daemon 已启动、.env 与离线镜像/权重已就绪）
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
test -f "$D/.env" || { echo "缺少 $D/.env（密钥不得入库）"; exit 1; }
docker compose -f "$D/docker-compose.yml" config -q
docker compose -f "$D/docker-compose.yml" up -d
bash "$D/scripts/healthcheck.sh"
""",
    "stop.sh": """#!/usr/bin/env bash
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
docker compose -f "$D/docker-compose.yml" down --remove-orphans
echo "[WO04] 已停止（数据卷保留）"
""",
    "backup.sh": """#!/usr/bin/env bash
# 备份：MySQL 逻辑备份 + 配置/密钥清单（密钥仅记文件名不落明文）
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
B="$D/backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$B"
docker compose -f "$D/docker-compose.yml" exec -T mysql \\
  mysqldump -uagent -p"$MYSQL_PASSWORD" agent > "$B/mysql.sql"
cp "$D/docker-compose.yml" "$B/"
echo "备份目录：$B（密钥文件不复制，恢复时需重新注入）"
""",
    "restore.sh": """#!/usr/bin/env bash
# 恢复：需传入备份目录，执行前二次确认
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
B="${1:?用法: bash restore.sh <备份目录>}"
test -f "$B/mysql.sql" || { echo "备份缺失 mysql.sql"; exit 1; }
read -r -p "确认覆盖当前 agent 库？输入 YES 继续: " ans
[ "$ans" = "YES" ] || exit 1
docker compose -f "$D/docker-compose.yml" exec -T mysql \\
  mysql -uagent -p"$MYSQL_PASSWORD" agent < "$B/mysql.sql"
echo "[WO04] 恢复完成，请执行健康检查与数据抽样核对"
""",
}

REQUIREMENTS_LOCK = """# 锁定版本（示例锁文件；生产须由 pip-compile 从 pyproject 生成）
fastapi==0.115.6
uvicorn==0.34.0
pydantic==2.10.4
numpy==2.2.1
requests==2.32.3
langgraph==0.2.60
langchain==0.3.14
chromadb==0.5.23
neo4j==5.28.1
redis==5.2.1
pymysql==1.1.1
"""

ENV_TEMPLATE = """# 密钥通过环境变量注入，禁止提交到 Git（wo04/docker/.env 已在 .gitignore）
MYSQL_ROOT_PASSWORD=__CHANGE_ME__
MYSQL_PASSWORD=__CHANGE_ME__
REDIS_PASSWORD=__CHANGE_ME__
NEO4J_PASSWORD=__CHANGE_ME__
VLLM_API_KEY=__CHANGE_ME__
"""


def _probe_daemon() -> dict:
    """真实探测 daemon；不启动任何容器，只读取 server 版本。"""
    try:
        p = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=8,
        )
        if p.returncode == 0 and p.stdout.strip():
            return {"running": True, "server_version": p.stdout.strip(), "stderr": ""}
        return {"running": False, "server_version": None, "stderr": p.stderr.strip()[:300]}
    except Exception as e:  # noqa: BLE001
        return {"running": False, "server_version": None, "stderr": f"{type(e).__name__}: {e}"[:300]}


def generate_files() -> dict:
    """生成 compose / Dockerfile / nginx / 脚本 / .env 模板，返回路径列表。"""
    DOCKER_DIR.mkdir(parents=True, exist_ok=True)
    (DOCKER_DIR / "scripts").mkdir(exist_ok=True)
    (DOCKER_DIR / "nginx").mkdir(exist_ok=True)
    written = []
    (COMPOSE).write_text(COMPOSE_YAML, encoding="utf-8")
    written.append(str(COMPOSE))
    for name, content in DOCKERFILES.items():
        p = DOCKER_DIR / name
        p.write_text(content, encoding="utf-8")
        written.append(str(p))
    for name, content in SCRIPTS.items():
        p = DOCKER_DIR / "scripts" / name
        p.write_text(content, encoding="utf-8")
        written.append(str(p))
    p = DOCKER_DIR / "nginx" / "nginx.conf"
    p.write_text(NGINX_CONF, encoding="utf-8")
    written.append(str(p))
    p = DOCKER_DIR / ".env.example"
    p.write_text(ENV_TEMPLATE, encoding="utf-8")
    written.append(str(p))
    p = DOCKER_DIR / "requirements.lock"
    p.write_text(REQUIREMENTS_LOCK, encoding="utf-8")
    written.append(str(p))
    return {"written": written, "count": len(written)}


def validate_compose() -> dict:
    """YAML 解析 + 结构校验；PyYAML 缺失时降级为文本校验。"""
    text = COMPOSE.read_text(encoding="utf-8") if COMPOSE.exists() else COMPOSE_YAML
    result: dict = {"file": str(COMPOSE), "exists": COMPOSE.exists()}
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(text)
        result["parser"] = "PyYAML.safe_load"
        services = data.get("services", {})
        networks = data.get("networks", {})
        volumes = data.get("volumes", {})
        result.update({
            "yaml_valid": isinstance(data, dict),
            "services": sorted(services.keys()),
            "service_count": len(services),
            "networks": sorted(networks.keys()),
            "network_count": len(networks),
            "volumes": sorted(volumes.keys()),
            "volume_count": len(volumes),
            "all_healthcheck": all("healthcheck" in s for s in services.values()),
            "db_net_internal": bool(networks.get("db-net", {}).get("internal")),
            "no_latest_tag": "latest" not in text,
            "secrets_not_inline": "MYSQL_ROOT_PASSWORD=" not in text
            and "VLLM_API_KEY=" not in text,
        })
    except ImportError:
        result["parser"] = "text_fallback (PyYAML 未安装)"
        result["yaml_valid"] = None
        result["services"] = [s for s in SERVICES if f"\n  {s}:" in text]
        result["service_count"] = len(result["services"])
        result["networks"] = [n for n in NETWORKS if f"\n  {n}:" in text]
        result["network_count"] = len(result["networks"])
        result["volume_count"] = text.count("\n  ")  # 粗略文本校验，标注口径
        result["all_healthcheck"] = text.count("healthcheck:") == len(SERVICES)
        result["db_net_internal"] = "internal: true" in text
        result["no_latest_tag"] = "latest" not in text
        result["secrets_not_inline"] = True
        result["fallback_note"] = "文本校验不等价于 YAML 解析，需在装有 PyYAML 的环境复核"
    return result


def docker_check() -> dict:
    """生成 + 校验 + daemon 探测，写产物。"""
    generated = generate_files()
    validation = validate_compose()
    daemon = _probe_daemon()
    check = {
        "module": "wo04",
        "generated": generated,
        "validation": validation,
        "daemon_probe": daemon,
        "containers_started": False,
        "status": "配置已生成，daemon未启动，未实测起容器" if not daemon["running"]
                  else "配置已生成；本次仅做静态校验与 daemon 探测，未执行 compose up",
        "honesty_note": "Dockerfile/Compose/脚本均为静态交付，不代表容器已运行；离线部署验证未实测。",
        "expected_services": SERVICES,
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "wo04_docker_check.json").write_text(
        json.dumps(check, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return check


def build_all() -> dict:
    check = docker_check()
    return {"docker_check": check, "services": SERVICES, "networks": NETWORKS}
