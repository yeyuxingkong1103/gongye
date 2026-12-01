# Scada-LTS 本地化部署指南

> 工单01 · 部署环节交付物
> 目标：把「开源 SCADA + ERP + EAM」三件套在本机跑起来，供诊断 Agent 联调与验收；同时保留切回真实 Scada-LTS 的开关。
> 本文档同时给出**官方真实部署**（源码构建 / 官方容器）与**本次实验环境实际采用**的契约等价仿真服务两种路径。

---

## 一、环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11 或 Linux（本文脚本同时提供 `.ps1` 与 `.sh`） |
| Python | 3.12（最低 3.10） |
| Docker | 可选，仅在采用官方容器方案时需要 Docker Desktop / Engine 20+ |
| JDK / Tomcat | 仅源码构建方案需要：JDK 8+、Tomcat 8.5 |
| MySQL | 仅官方部署方案需要：MySQL 8.0 |
| 端口 | 18080（Scada 兼容服务）、18081（ERP）、18082（EAM）；官方方案使用 8080 |

---

## 二、方案 A：官方源码构建（真实 Scada-LTS）

适用于需要「真机取证」的场景，构建产物为标准 `scadalts.war`。

```bash
# 1) 获取源码（本工单附件已提供 Scada-LTS-develop 副本）
git clone https://github.com/SCADA-LTS/Scada-LTS.git
cd Scada-LTS

# 2) 构建 WAR（需要 JDK 8+）
./gradlew clean build -x test
# 产物：build/libs/scadalts.war

# 3) 初始化数据库（MySQL 8）
mysql -uroot -p -e "CREATE DATABASE scadalts DEFAULT CHARSET utf8mb4;"
mysql -uroot -p scadalts < db/createTables-MySQL.sql

# 4) 部署到 Tomcat 8.5
cp build/libs/scadalts.war $CATALINA_HOME/webapps/
$CATALINA_HOME/bin/startup.sh

# 5) 访问并完成初始化向导
#    http://localhost:8080/Scada-LTS/    （默认账号 admin/admin）
```

REST 接口基址：`http://localhost:8080/Scada-LTS/api`
（`PointValueAPI.java` 的 `getValue`、`EventsAPI.java` 的 `events/search` 均挂在该前缀下）

## 三、方案 B：官方容器部署（MySQL 8 + scadalts/scadalts:latest）

```yaml
# docker-compose-official.yml
version: "3.8"
services:
  mysql:
    image: mysql/mysql-server:8.0.32
    container_name: scadalts-mysql
    environment:
      MYSQL_ROOT_PASSWORD: scada123
      MYSQL_DATABASE: scadalts
      MYSQL_USER: scada
      MYSQL_PASSWORD: scada123
      TZ: Asia/Shanghai
    volumes:
      - mysql-data:/var/lib/mysql
    restart: unless-stopped

  scadalts:
    image: scadalts/scadalts:latest
    container_name: scadalts
    depends_on:
      - mysql
    environment:
      MYSQL_HOST: mysql
      MYSQL_DATABASE: scadalts
      MYSQL_USER: scada
      MYSQL_PASSWORD: scada123
    ports:
      - "8080:8080"
    volumes:
      - scada-data:/opt/scadalts/data
    restart: unless-stopped

volumes:
  mysql-data:
  scada-data:
```

```bash
docker compose -f docker-compose-official.yml up -d
docker compose -f docker-compose-official.yml logs -f scadalts   # 等待 init 完成
# 浏览器访问 http://localhost:8080/Scada-LTS/ ，账号 admin/admin
```

## 四、本次实验环境的实际落地方式（契约等价仿真服务）

**约束**：本机 Docker Engine 未启动，镜像仓库拉取受限，无法完成官方容器部署。
**做法**：从 `Scada-LTS-develop/src` 逆向 `PointValueAPI.java`、`EventsAPI.java`，在字段与状态码级别复刻 REST 契约，用 FastAPI 实现等价服务：

| 真实接口 | 兼容服务实现 | 说明 |
|---|---|---|
| `POST /api/login` → `Set-Cookie: JSESSIONID` | `scada_connector/mock_server.py` | 账号 admin/admin，返回 userId 与 permissions |
| `GET /api/point_value/getValue/{xid}` | 同上 | 字段同 `DataPointValueToJSON`，并显式补 `quality` |
| `GET /api/point_value/getLatestValues?xids=` | 同上 | 批量取 8 点，降 RTT |
| `POST /api/events/search` | 同上 | 支持 alarmLevel/status/keywords/limit/offset |
| `POST/PUT /api/events/ack/{id}` | 同上 | 置 acknowledged=true |
| `GET /api/events/datapoint/{id}` | 同上 | 按数据点查告警 |
| `GET /`（仪表盘） | 同上 | 中文点值仪表盘，3 秒刷新，供截图取证 |

启动方式（Windows）：

```powershell
cd "部署"
powershell -ExecutionPolicy Bypass -File start.ps1
# 或使用 bash
bash install.sh   # 首次：建 venv 装依赖
bash start.sh
```

启动后：

- Scada 兼容服务：<http://127.0.0.1:18080/>（点值仪表盘）
- ERP 备件服务：<http://127.0.0.1:18081/>（库存看板）
- EAM 工单服务：<http://127.0.0.1:18082/>（工单看板）

容器方式（三服务同镜像，参数化启动）：

```bash
cd "部署"
docker compose up -d --build
docker compose ps
docker compose logs -f scada
```

## 五、切回真实 Scada-LTS 的开关

客户端不硬编码地址，**只改一处配置即可切回真实服务，无需改一行代码**：

```powershell
# 方式 1：环境变量（推荐，容器/CI 同样适用）
$env:SCADA_BASE_URL   = "http://127.0.0.1:8080/Scada-LTS"
$env:SCADA_USER       = "admin"
$env:SCADA_PASSWORD   = "admin"
$env:ERP_BASE_URL     = "http://127.0.0.1:18081"   # 接真实 ERP 时替换
$env:EAM_BASE_URL     = "http://127.0.0.1:18082"   # 接真实 EAM 时替换
```

```python
# 方式 2：代码内显式指定
from scada_connector import ScadaClient
client = ScadaClient(base_url="http://127.0.0.1:8080/Scada-LTS")
```

切换注意点：

1. 真实 Scada-LTS 的 `getLatestValues` 可能返回裸数组，`ScadaClient.get_latest_values()` 已兼容两种形态；
2. 真实响应不含独立 `quality` 字段，客户端按「有则用、无则按 value 判空」降级，符合契约文档说明；
3. 路径前缀含 `/Scada-LTS` 时必须写进 `base_url`，客户端只在其后拼接 `/api/...`；
4. 会话空闲 30 分钟过期，客户端 25 分钟主动重登，切到真实服务后行为一致。

## 六、部署自检清单

```bash
# 1) 健康检查
curl http://127.0.0.1:18080/health
curl http://127.0.0.1:18081/health
curl http://127.0.0.1:18082/health

# 2) 契约探针（8 项）
cd "研发/代码" && python -m scada_connector.probe

# 3) 端到端验收（10 项）
python "测试/验收脚本/acceptance_check.py"
```

预期：探针 8/8 通过；验收 10/10 PASS。实测记录见 `部署验证记录.md`。
