# Scada-LTS 本地化部署指南（交付物 · 部署）

> 目标：基于 GitHub 开源仓库 [Scada-LTS/Scada-LTS](https://github.com/Scada-LTS/Scada-LTS) 的 README，完成本地化部署并跑通 RESTful 接口（实时测点抓取 + 活跃告警检索），为诊断 Agent 提供实时参数交叉校验能力。

---

## 一、部署方式选型（推荐 Docker）

| 方式 | 适用场景 | 说明 |
|---|---|---|
| **Docker Compose（推荐）** | 快速验证接口契约 | 一条命令拉起应用 + MariaDB，最省事 |
| 源码编译 | 需要改源码做二次开发 | 依赖 JDK 11、Maven、Node 前端构建，链路长 |
| Tomcat 手工部署 | 已有现成 Tomcat 环境 | 需自行准备 war 包与数据库 |

## 二、Docker 部署步骤（逐步执行，每步打勾）

```bash
# 步骤 1：拉取镜像（scadalts/scadalts 官方镜像）
docker pull scadalts/scadalts

# 步骤 2：启动容器（应用内置数据库初始化脚本；端口 8080 映射）
docker run -d --name scada-lts \
  -p 8080:8080 \
  -e DATABASE_HOST=localhost \
  scadalts/scadalts

# 步骤 3：等待启动完成（首次启动需初始化数据库，约 1~3 分钟）
docker logs -f scada-lts
# 看到 Tomcat 启动完成 / 应用可访问即 OK

# 步骤 4：浏览器验证
# 打开 http://localhost:8080/Scada-LTS/ 使用默认账号 admin/admin 登录
```

**✅ 完成标记 1**：`http://localhost:8080/Scada-LTS/` 可登录，截屏留档（要求提供运行成功截图）。

## 三、数据点（DataPoint）准备

为覆盖要求的核心电气测点，登录后在「数据点」页面或使用 System Settings 虚拟数据源创建以下点（虚拟数据源即可满足接口连通性验证）：

| xid（按接口契约命名） | 类型 | 说明 |
|---|---|---|
| DP_MOTOR_01_CURRENT_U / V / W | 虚拟模拟量 | 三相电流，额定 15.4A |
| DP_INVERTER_01_DC_VOLT | 虚拟模拟量 | 直流母线电压，540V ±10% |
| DP_INVERTER_01_FREQ | 虚拟模拟量 | 变频器输出频率 0~50Hz |
| DP_INVERTER_01_TEMP | 虚拟模拟量 | IGBT 散热温度，阈值 65°C |
| DP_SERVO_01_ENC_BAT | 虚拟模拟量 | 编码器电池电压，失效判据 2.8V |

**✅ 完成标记 2**：上述测点在「数据点列表」中可见且值在刷新，截屏留档。

## 四、告警事件准备

- 为至少 1 个测点（建议 DP_INVERTER_01_TEMP）配置**高限报警**（>65°C → LEVEL_URGENT），制造一条活跃告警用于 TC04 验证；
- 或在「事件定义」中手工触发一次事件。

**✅ 完成标记 3**：`GET /api/events/search?acknowledged=false` 能返回至少 1 条活跃告警。

## 五、接口连通性验收

```bash
# 进入 测试/ 目录执行验证脚本（或 curl 版）
cd 测试
python scada_lts_api_probe.py --host http://localhost:8080 --user admin --pass admin
# 或: bash scada_lts_api_probe.sh
```

验收口径（全部 ✅ 才算通过，汇总表对齐答辩格式）：

| 用例 | 内容 | 状态 |
|---|---|---|
| TC01 | /api/login 认证与 Cookie 下发 | ⬜ |
| TC02 | getValue/{xid} 返回数值/时间戳/质量位 | ⬜ |
| TC03 | getLatestValues 批量快照 | ⬜ |
| TC04 | events/search 活跃告警（ERR 类） | ⬜ |
| TC05 | 阈值交叉校验→置信度拉升联动冒烟 | ⬜ |
| TC06 | 会话生命周期保持 | ⬜ |

## 六、常见问题

| 现象 | 处理 |
|---|---|
| 容器起不来 / 数据库连不上 | 首次启动必须等待数据库初始化完成；检查 `docker logs` |
| 登录 401 | 默认 admin/admin；若改过密码在环境变量或管理界面重置 |
| getValue 返回 404 | xid 不存在或未启用数据点；核对数据点 xid 拼写 |
| events/search 空结果 | 未配置事件定义或告警已确认；先造一条活跃告警再测 |

## 七、与母胎产品的接线说明

- 认证：生产环境建议为 Agent 建独立低权限账号，走 Session Cookie 任务级生命周期（~30min 无操作过期，任务结束销毁）；
- Agent 联动：诊断 Agent 在"过欠压/过热"判定时调用 `getValue/{xid}`，实测值超出点检阈值（阈值字典见《点检标准/日点检表.md》）→ 诊断置信度拉升至 0.90+；
- 告警联动：`events/search` 取到活跃告警码（如 ERR04）→ 自动执行黑话转写与知识图谱快速锚定。
