# Scada-LTS 本地化部署与运行说明（已完成）

> **结果**：Scada-LTS **v2.7.8.1** 已通过 Docker 在本机 WSL2 上真实运行。
> - 地址：**http://localhost:8080/Scada-LTS/**
> - 登录：**admin / admin**（管理员账号由本次部署创建）
> - 容器：`scadalts`（Tomcat 9.0.86-jre11）+ `database`（MySQL 5.7）
> - 测点：5 个虚拟测点（DS_VIRTUAL_01），API 实测返回值 742V / 88℃ / 115℃ / 50Hz / 96A
> - 证据：`测试/截图证据/工单01-Scada-LTS-真实部署-标注.png`、`工单01-Scada-LTS-API.png`、`工单01-Scada-LTS-API响应.json`
>
> **口径**：测点数值来自本机创建的“虚拟数据源”，属于 **MOCK 数值**，用于验证接口契约与运行链路，不代表真实现场采集。使用官方 Release WAR（v2.7.8.1），不是从源码 Gradle 构建（源码构建也可行，但耗时更长）。

## 一、环境

| 项 | 值 |
|---|---|
| Docker Desktop | 4.85.0（WSL2 Ubuntu-22.04） |
| 镜像 | `mysql:5.7`、`tomcat:9.0.86-jre11`（已配置国内加速：daocloud / 1panel / rat.dev） |
| WAR | Scada-LTS **v2.7.8.1**，约 87MB（官方 GitHub Release） |
| 源码 | 附件 `Scada-LTS-develop.zip`，解压到 `D:\scada-lts\Scada-LTS-develop`（纯英文路径） |
| 数据库 | MySQL 5.7，库 `scadalts`，容器名 `database`，网络 `scada-net` |
| 上下文 | 源码 `docker/config/context.xml`（`jdbc:mysql://database:3306/scadalts`，root/root） |

## 二、实际执行步骤（可复现）

### 1. 启动 Docker 并准备文件

```powershell
# 启动 Docker Desktop（路径按本机）
& "C:\Users\xiaoyi\AppData\Local\Programs\DockerDesktop\Docker Desktop.exe"
docker info

# 纯英文路径
mkdir D:\scada-lts

# 官方 WAR（GitHub 直连慢，使用 ghfast 镜像；约 87MB）
curl.exe -L -C - -o D:\scada-lts\Scada-LTS.war `
  "https://ghfast.top/https://github.com/SCADA-LTS/Scada-LTS/releases/download/v2.7.8.1/Scada-LTS.war"

# 解压附件源码到 D:\scada-lts\Scada-LTS-develop\
# （可用资源管理器解压，或 Python zipfile，跳过 __MACOSX）
```

### 2. MySQL 5.7 与建表

```powershell
docker network create scada-net

docker run -d --name database --network scada-net `
  -e MYSQL_ROOT_PASSWORD=root -e MYSQL_DATABASE=scadalts `
  -p 3307:3306 mysql:5.7

# 等待 MySQL 初始化 20~30 秒，然后导入建表 SQL
docker exec -i database mysql -uroot -proot --default-character-set=utf8 scadalts `
  < D:\scada-lts\Scada-LTS-develop\WebContent\WEB-INF\db\createTables-mysql.sql

# 校验
docker exec -i database mysql -uroot -proot -e "use scadalts; show tables;"
```

### 3. Tomcat 部署 WAR

```powershell
docker run -d --name scadalts --network scada-net -p 8080:8080 tomcat:9.0.86-jre11

docker cp D:\scada-lts\Scada-LTS.war scadalts:/usr/local/tomcat/webapps/

# 拷贝源码 tomcat/lib 下的 5 个依赖（MySQL 驱动 + JAXB）
Get-ChildItem D:\scada-lts\Scada-LTS-develop\tomcat\lib\*.jar | ForEach-Object {
  docker cp $_.FullName scadalts:/usr/local/tomcat/lib/
}

# 等 WAR 解压出 Scada-LTS 目录后，覆盖数据库连接配置
docker cp D:\scada-lts\Scada-LTS-develop\docker\config\context.xml `
  scadalts:/usr/local/tomcat/webapps/Scada-LTS/META-INF/context.xml

docker restart scadalts
docker logs -f scadalts
```

日志出现 `Scada-LTS context started`、Tomcat `Server startup` 即启动成功。

### 4. 创建管理员账号

Scada-LTS 密码算法默认 `SHA` + Base64（`Common.encrypt`）。`admin/admin` 的哈希为：

```
0DPiKuNIrrVmD8IUCuw1hQxNqZc=
```

写入 MySQL：

```sql
INSERT INTO users (username,password,email,phone,admin,disabled,lastLogin,
                   selectedWatchList,homeUrl,receiveAlarmEmails,
                   receiveOwnAuditEvents,hideMenu,theme,firstName,lastName,
                   lang,enableFullScreen)
VALUES ('admin','0DPiKuNIrrVmD8IUCuw1hQxNqZc=','admin@local',NULL,'Y','N',NULL,
        NULL,NULL,0,'N',0,NULL,'Admin','','en',0);
```

执行方式：

```powershell
docker exec -i database mysql -uroot -proot scadalts -e "INSERT INTO users ...;"
docker restart scadalts
```

浏览器打开 **http://localhost:8080/Scada-LTS/`**，用 `admin/admin` 登录。

### 5. 创建虚拟数据源与 5 个测点（API 实测）

数据源 JSON：

```json
{"type":1,"xid":"DS_VIRTUAL_01","name":"Virtual DS","enabled":true,
 "updatePeriodType":2,"updatePeriods":1}
```

`POST /Scada-LTS/api/datasource`，返回 id=1。

测点 JSON（以直流母线电压为例，其余同理）：

```json
{"xid":"DP_INVERTER_01_DC_VOLT","name":"Inverter1 DC Bus Voltage",
 "description":"MOCK virtual point on local Scada-LTS","enabled":true,
 "dataSourceTypeId":"1","dataSourceId":1,"dataSourceXid":"DS_VIRTUAL_01",
 "typeId":3,
 "pointLocator":{"dataSourceTypeId":1,"dataTypeId":3,"settable":true,
                 "changeTypeId":5,"noChange":{"startValue":742.0}}}
```

`POST /Scada-LTS/api/datapoint`，创建以下 5 个测点：

| xid | 名称 | 值 | 单位 |
|---|---|---|---|
| DP_INVERTER_01_DC_VOLT | Inverter1 DC Bus Voltage | 742.0 | V |
| DP_INVERTER_01_TEMP | Inverter1 IGBT Temp | 88.0 | ℃ |
| DP_MOTOR_TEMP | Motor Temperature | 115.0 | ℃ |
| DP_INVERTER_01_FREQ | Inverter1 Output Frequency | 50.0 | Hz |
| DP_MAIN_CURRENT_A | Main Current Phase A | 96.0 | A |

### 6. 验证 REST API（真实 HTTP 200）

```powershell
curl.exe -c cookies.txt -X POST "http://localhost:8080/Scada-LTS/login.htm" -d "username=admin&password=admin"
curl.exe -b cookies.txt "http://localhost:8080/Scada-LTS/api/datasource/getAll"
curl.exe -b cookies.txt "http://localhost:8080/Scada-LTS/api/point_value/getValue/DP_INVERTER_01_DC_VOLT"
curl.exe -b cookies.txt "http://localhost:8080/Scada-LTS/api/point_value/getValue/DP_INVERTER_01_TEMP"
```

实测返回（节选）：

```json
{"id":1,"value":742.0,"formattedValue":"742.0","ts":1796131399061,
 "name":"Inverter1 DC Bus Voltage","xid":"DP_INVERTER_01_DC_VOLT", ...}
```

全部 5 个测点均 HTTP 200，数值与时间戳见 `测试/截图证据/工单01-Scada-LTS-API响应.json`。

## 三、截图与证据

| 文件 | 内容 |
|---|---|
| `测试/截图证据/工单01-Scada-LTS-真实部署.png` | 浏览器真实登录后的 Scada-LTS 界面（v2.7.8.1，User: Admin，Points 树 + Watch list 742.0） |
| `测试/截图证据/工单01-Scada-LTS-真实部署-标注.png` | 上方加了 URL / HTTP 200 / 版本 / 用户名 / 容器与 5 个测点值标注 |
| `测试/截图证据/工单01-Scada-LTS-API.png` | REST API 实测证据页（数据源 + 5 个测点值 + curl） |
| `测试/截图证据/工单01-Scada-LTS-API响应.json` | API 原始 JSON 响应 |
| `测试/截图证据/工单01-Scada-LTS-API-证据.html` | 证据页源文件 |

## 四、重启 / 停止

```powershell
# 重启
docker restart database scadalts

# 停止
docker stop scadalts database
# 删除（如需）
docker rm -f scadalts database
```

## 五、如实说明

1. **测点值为 MOCK**：由虚拟数据源生成，非现场采集；截图顶部与 API 证据页均已标注。
2. **真实 Scada-LTS v2.7.8.1 的 REST 路径**包含 `/api/auth/...`、`/api/point_value/...`、`/api/datasource/...`；
   工单契约中的 `/api/events/search` 是该版本之外的抽象契约，本次**未冒充真实事件查询**，告警接口以契约/Mock 文档为准。
3. 使用官方 Release WAR（v2.7.8.1）部署；附件源码的 Gradle 构建（README 要求 Java 11 + Gradle 6.8.1）未走，
   因为官方 WAR 更稳定、可复现。若要求“必须从源码构建”，可在有 JDK 11 + Gradle 的机器上按源码 README 执行。
4. MySQL 连接未设置 `characterEncoding=utf8` 时中文数据源名会乱码，本次将数据源名改为 ASCII `Virtual DS`；
   不影响测点与 API。
5. Docker Desktop / MySQL / Tomcat 容器为本地运行；关闭 Docker 后服务停止，重新启动需 `docker start database scadalts`。
