# Scada-LTS 本地化部署说明

## 一、部署目标

在本地运行 Scada-LTS v2.7.8.1，提供可访问的 Web 控制台与 REST API，用于验证：

- 测点实时值获取：`GET /api/point_value/getValue/{xid}`
- 批量测点快照：`GET /api/point_value/getLatestValues?xids=...`
- 活跃告警检索：`GET /api/events/search?acknowledged=false&alarmLevel=CRITICAL`

## 二、本次验证环境（已实际跑通）

| 组件 | 版本/位置 |
|---|---|
| Scada-LTS | v2.7.8.1（官方 Release WAR） |
| Servlet 容器 | Apache Tomcat 9.0.105 |
| JDK | Zulu OpenJDK 11.0.33 |
| 数据库 | MySQL 8.0（WSL Ubuntu 22.04，端口 3306） |
| 浏览器访问 | http://localhost:8080/Scada-LTS/ |
| 默认账号 | admin / admin |

> 说明：官方 Docker 镜像使用 MySQL 5.7；本次采用 Tomcat + MySQL 8 手工部署，已处理 MySQL 8 的函数创建权限与 Scada-LTS 重复初始化问题。生产环境建议直接使用 `install_scada_lts.sh` 的 Docker 方案。

## 三、关键步骤

### 3.1 准备数据库

```sql
-- MySQL 8 默认开启 binlog，创建存储函数需要放开信任开关
SET GLOBAL log_bin_trust_function_creators = 1;
CREATE DATABASE scadalts CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'root'@'%' IDENTIFIED WITH mysql_native_password BY 'root';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'%' WITH GRANT OPTION;
FLUSH PRIVILEGES;
```

> 若使用 MySQL 5.7，可跳过 `log_bin_trust_function_creators`；Docker 方案默认使用 5.7。

### 3.2 部署 WAR

1. 下载官方 Release：`Scada-LTS.war`（v2.7.8.1，约 91 MB）；
2. 放入 `%CATALINA_HOME%\webapps\`；
3. 将 MySQL 驱动 `mysql-connector-j-8.0.33.jar` 放入 `%CATALINA_HOME%\lib\`；
4. 修改 `conf/Catalina/localhost/Scada-LTS.xml` 与 `webapps/Scada-LTS/META-INF/context.xml` 中的 JDBC URL，指向实际数据库；
5. 使用 JDK 11 启动：`startup.bat`。

### 3.3 已处理的两个兼容问题

| 问题 | 现象 | 处理 |
|---|---|---|
| MySQL 8 创建函数失败 | Flyway 在 `V1_1__ViewsHierarchy` 失败，后续表结构不完整 | 执行 `SET GLOBAL log_bin_trust_function_creators=1` 后重建 `scadalts` 库，让 Flyway 从 V1 全量迁移 |
| Scada-LTS 重复初始化 | `ContextFactory.initGlobal` 抛 `IllegalStateException`，登录页 500 | 将 Spring 事件监听 `ScadaContextRefreshedEvent` 编译为 no-op 补丁类，覆盖 `WEB-INF/classes/.../ScadaContextRefreshedEvent.class`，保留 Servlet 容器一次初始化 |

> 补丁源码见仓库外的部署记录；核心逻辑：`onApplicationEvent(ContextRefreshedEvent event) {}`。该问题由 `MangoContextListener` 同时被容器与 Spring 事件调用导致。

### 3.4 验证命令

```bash
# 登录页
curl -I http://localhost:8080/Scada-LTS/login.htm

# API 验证（需先登录或使用 Basic Auth）
bash 02_数据源与接口/curl_examples.sh
python3 02_数据源与接口/scada_lts_client.py \
  --base-url http://localhost:8080/Scada-LTS \
  --xid DP_INVERTER_01_DC_VOLT --events
```

## 四、Docker 一键部署（推荐用于交付复现）

```bash
sudo bash 05_测试与部署/install_scada_lts.sh
# 访问 http://localhost:8080/Scada-LTS/
# 默认 admin/admin
```

停止/启动：

```bash
bash 05_测试与部署/stop_scada_lts.sh
bash 05_测试与部署/start_scada_lts.sh
```

## 五、运行截图

| 截图 | 说明 |
|---|---|
| `截图/01_scada_login.png` | 登录页 |
| `截图/02_scada_dashboard.png` | 登录后主界面（User: admin，版本 2.7.8.1） |
| `截图/03_scada_data_sources.png` | Virtual 数据源与测点列表 |
| `截图/04_scada_point_details.png` | 测点 DP_INVERTER_01_DC_VOLT 配置 |
| `截图/05_api_point_value.png` | API 实时值返回（value=540.0） |
| `截图/06_api_events.png` | API 活跃告警返回（rows + total） |
| `截图/api_results.json` | API 原始响应留档 |

> 截图文件位于本目录 `截图/`；API 返回同时以 JSON 文本留档，避免仅凭截图无法复核。

## 六、验收对照

| 工单要求 | 证据 |
|---|---|
| 基于 GitHub README 完成本地化部署 | 本说明 + 截图 |
| 提供运行成功截图 | `截图/01~05` |
| Scada-LTS 点表与 API 契约 | `02_数据源与接口/scada_points.json`、`scada_api_contract.json` |
| 可执行验证用例 | `scada_lts_client.py`、`curl_examples.sh`、`test_scada_client.py` |
