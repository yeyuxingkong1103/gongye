# Scada-LTS 本地化部署说明（工单01 二、2(1)）

> 目标：在客户内网部署开源 Scada-LTS，验证核心电气测点（三相电流、直流母线电压、变频器输出频率、
> IGBT 散热温度）与报警事件的 RESTful 接口连通性，供诊断 Agent 做“现场实际参数交叉校验”。

## 1. 前置条件

- Linux 服务器（4C8G 起）或 Windows 开发机 + Docker Desktop
- JDK 17、MySQL 8.0（Scada-LTS 使用 MySQL 存历史数据）
- 内网可放行 8080 端口；Tomcat 部署

## 2. Docker 方式（推荐，内网离线镜像）

```bash
# 1) 导入离线镜像（内网环境）
docker load -i scadalts-2.7.0.tar

# 2) 启动 MySQL 与 Scada-LTS
docker compose -f docker/scada/docker-compose.yml up -d

# 3) 健康检查
curl -u admin:admin http://127.0.0.1:8080/api/login
```

`docker/scada/docker-compose.yml` 关键片段：

```yaml
services:
  mysql:
    image: mysql:8.0
    environment:
      MYSQL_ROOT_PASSWORD: scada_root
      MYSQL_DATABASE: scadalts
    volumes: [ "scada_mysql:/var/lib/mysql" ]
  scadalts:
    image: scadalts/scadalts:2.7.0
    ports: [ "8080:8080" ]
    depends_on: [ mysql ]
    environment:
      DB_HOST: mysql
      DB_NAME: scadalts
volumes:
  scada_mysql:
```

## 3. 测点配置（与 Agent 契约对齐）

在 Scada-LTS Web 控制台「数据点」中建立以下 xid，确保与 `接口契约文档.md` 一致：

| xid | 名称 | 单位 | 正常范围 |
|---|---|---|---|
| DP_INVERTER_01_PHASE_A | 变频器 A 相电流 | A | 0~180 |
| DP_INVERTER_01_DC_VOLT | 直流母线电压 | V | 510~580 |
| DP_INVERTER_01_OUT_FREQ | 变频器输出频率 | Hz | 0~50 |
| DP_INVERTER_01_TEMP | IGBT 散热温度 | °C | 0~75 |
| DP_MOTOR_TEMP | 主起升电机温度 | °C | 0~85 |

报警事件：建立 `ERR04 Hardware Overcurrent` 数据源事件，触发条件为 A 相电流 > 180A 持续 2s。

## 4. 连通性验收步骤

```bash
# 1) 取实时值
curl -u admin:admin "http://127.0.0.1:8080/api/point_value/getValue/DP_INVERTER_01_DC_VOLT"
# 2) 取活跃告警
curl -u admin:admin "http://127.0.0.1:8080/api/events/search?acknowledged=false&alarmLevel=1"
```

期望：返回 `value`、`timestamp`、`quality` 与 ERR04 事件；把返回 JSON 留存为截图/日志证据。

## 5. 与 Agent 对接

在 `.env` 中配置：

```dotenv
SCADA_BASE_URL=http://<scada-host>:8080
SCADA_USER=admin
SCADA_PASS=admin
```

`agent/tools/scada.py` 会自动走真实 HTTP；连接失败时降级 Mock 并在响应标注 `source=mock`，
**Mock 状态下不应出具“真实生产系统集成”结论**。

## 6. 截图证据要求

部署完成后需补充以下截图（存放在 `截图/` 目录）：

1. `SCADA_01_登录成功.png` — 控制台登录后首页
2. `SCADA_02_测点列表.png` — 5 个核心测点及实时值
3. `SCADA_03_实时值接口返回.png` — `getValue` 接口 JSON
4. `SCADA_04_活跃告警接口返回.png` — ERR04 事件 JSON

> 当前工作区无客户内网 Scada-LTS 环境，截图待真实环境执行后补齐；不以模拟界面代替。
