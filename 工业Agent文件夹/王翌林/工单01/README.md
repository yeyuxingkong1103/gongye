# 工单01 · 母胎产品解构、数据盘点与架构规格书 —— 交付索引

> 工单类型：产业认知型｜对标母胎：《基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统》（https://www.chenqy.net）
> 交付日期：2026-11-27｜版本：V1.0

本目录为工单01的全部交付物。四份主交付物 + 数据契约 + 代码/测试/部署证据均可直接打开核验。

---

## 一、四大交付物

| # | 交付物 | 文件 | 说明 |
|---|---|---|---|
| D1 | 业务解构与 ROI 核算报告 | [母胎产品业务解构与ROI业务核算报告.pdf](设计/01_业务解构与ROI/母胎产品业务解构与ROI业务核算报告.pdf) / [.md](设计/01_业务解构与ROI/母胎产品业务解构与ROI业务核算报告.md) | 3 类角色、4 大痛点、四模块、6 大 ROI、端到端闭环 |
| D1 | ROI 业务核算台账 | [ROI业务核算台账.xlsx](设计/01_业务解构与ROI/ROI业务核算台账.xlsx) | 4 个 sheet：ROI 总账 / 收益测算 / 测算假设 / 停机损失情景 |
| D2 | 数据源盘点与 SCADA 接口契约 | [工业数据源盘点清册与Scada-LTS接口契约.xlsx](设计/02_数据源与接口/工业数据源盘点清册与Scada-LTS接口契约.xlsx) / [工业数据源盘点清册.json](设计/02_数据源与接口/工业数据源盘点清册.json) | 8 目录 / 17 篇核心文档 / 23 项资产 |
| D3 | 工业黑话与规范术语映射词典 | [工业黑话与规范术语映射词典V1.0.json](研发/assets/术语词典/工业黑话与规范术语映射词典V1.0.json) / [.xlsx](设计/03_术语词典/工业黑话与规范术语映射词典V1.0.xlsx) | 63 组（要求 ≥30 组） |
| D4 | 系统业务流程与 Agent 架构技术规格书（PRD） | [系统业务流程与Agent架构技术规格书_PRD.pdf](设计/04_PRD与架构/系统业务流程与Agent架构技术规格书_PRD.pdf) / [.md](设计/04_PRD与架构/系统业务流程与Agent架构技术规格书_PRD.md) | As-Is/To-Be 泳道图、LangGraph 状态机、六要素 Schema、接口契约 |

---

## 二、验收红线对照

| 红线要求 | 完成情况 | 证据 |
|---|---|---|
| 1. 还原 3 类角色 + 4 大痛点，100% 对齐 6 大 ROI | ✅ | 报告第二章；`ROI业务核算台账.xlsx` |
| 2. 覆盖 EEMS 8 目录 17+ 核心文件，产出 Scada-LTS 取点/告警可执行验证与 Schema，产出 ERP/EAM Mock | ✅ | `设计/02_数据源与接口/`、`研发/src/`、`测试/fixtures/`；`scada_lts_client.py`、`curl_examples.sh`、`scada_api_contract.json`、`erp_spare_mock.json`、`eam_workorder_mock.json` |
| 3. 提炼 ≥30 组“黑话 ↔ 规范术语 ↔ 故障码/元器件”映射 | ✅ 63 组 | `设计/03_术语词典/`与`研发/assets/术语词典/` |
| 4. As-Is/To-Be 泳道图 + LangGraph 状态机图 + 严格溯源六要素 JSON Schema | ✅ | PRD 第 3、5 章；`设计/04_PRD与架构/流程图/*.mmd`、`图片/*.png`；`workorder_six_elements.schema.json` |
| 5. Scada-LTS 本地化部署并提供运行成功截图 | ✅ 实测 v2.7.8.1 | `测试/`、`部署/`；截图 01~07；`api_results.json` 原始响应 |

---

## 三、目录结构

```
工单01/
├── README.md
├── 设计/                 # 需求、业务架构、接口说明
├── 研发/                 # src全部源码、assets只读知识资产
├── 测试/                 # tests、黄金集、夹具、验收截图与记录
├── 优化/                 # JMeter计划、badcase、测量报告
└── 部署/                 # Linux安装、启停、依赖与容器配置
```


---

## 四、快速验证

```bash
# 1) Python 客户端单元测试（10 项）
python3 -m pytest -q 测试/tests

# 2) 六要素 Schema 校验（EAM 工单 Mock 应通过）
cd 设计/02_数据源与接口
python3 - <<'PY'
import json, jsonschema
schema = json.load(open("workorder_six_elements.schema.json", encoding="utf-8"))
doc = json.load(open("../../测试/fixtures/eam_workorder_mock.json", encoding="utf-8"))
jsonschema.validate(doc["workorder"], schema)
print("schema OK:", doc["workorder"]["workorder_no"])
PY
cd ../..

# 3) 接口黑盒验证（需 Scada-LTS 已启动）
BASE_URL=http://<scada-host>:8080/Scada-LTS SCADA_USER=admin SCADA_PASSWORD=admin \
  bash 测试/curl_examples.sh
```

部署与启动见 [Scada-LTS部署说明.md](部署/Scada-LTS部署说明.md)。

---

## 五、运行截图

| 截图 | 内容 |
|---|---|
| [01_scada_login.png](测试/截图/01_scada_login.png) | 登录页 |
| [02_scada_dashboard.png](测试/截图/02_scada_dashboard.png) | 登录成功主界面（v2.7.8.1） |
| [03_scada_data_sources.png](测试/截图/03_scada_data_sources.png) | 数据源列表 |
| [04_scada_point_details.png](测试/截图/04_scada_point_details.png) | 测点详情（DP_INVERTER_01_DC_VOLT=540.0） |
| [05_api_point_value.png](测试/截图/05_api_point_value.png) | 实时取值 API 200 |
| [06_api_events.png](测试/截图/06_api_events.png) | 告警检索 API 200 |
| [07_scada_users.png](测试/截图/07_scada_users.png) | 用户管理页 |

---

## 六、已知边界与说明

1. **Scada-LTS 版本差异**：实测版本 v2.7.8.1 未暴露 `/api/point_value/getLatestValues`，且 `/api/events/search` 仅接受 POST。Python 客户端已实现 404 回退与 POST 调用，差异记录于 `scada_api_contract.json` 的 `compatibility_strategy`。
2. **跨主机告警接口**：Windows 宿主机 `localhost` 访问 events 返回 200，WSL 跨主机访问返回 500；生产建议 Agent 与 Scada-LTS 同机/同网段部署，详见测试报告 2.1 节。
3. **数据口径**：ROI 金额为基于母胎公开案例的推演测算，非客户实测财务数据，测算假设已在台账“测算假设”sheet 中显式列出。
4. **性能/压力测试（JMeter/QPS）**：属于后续研发与性能工单的范畴，工单01 为产业认知型，不强制；本工单已完成部署验证、接口黑盒与单元测试。

## 七、迁移后验证与真实缺项（2026-11-30）

- 客户端：`研发/src/scada_lts_client.py`；接口Schema/说明：`设计/02_数据源与接口/`；Mock：`测试/fixtures/`；运行只读测点/词典：`研发/assets/`。
- 多截图：`测试/截图/`已有七张Scada-LTS界面/API截图和原始响应，属于历史验收证据；本次未重新人工操作Scada-LTS或伪造截图。
- 自动化：`测试/tests/test_scada_client.py`为pytest函数测试，假Session隔离网络；尚无unittest.TestCase/pyunit套件。黑盒shell脚本已归`测试/`，本次不连接服务重测。
- 压力/性能：01没有JMeter计划、QPS测量或测量报告，明确为缺项，不用02数据冒充。`优化/`预留但无虚构报告。
- 部署：`部署/`有Linux Docker安装、启停shell与compose；不提供01独立conda/CUDA安装及实测证据。这些属于缺项，不能以Docker部署替代GPU验收。
- 本次禁止启动01占用8080的容器；未修改Windows scada-runtime或MySQL。

本次迁移验证：迁移前49项通过（1.77s），迁移后49项通过；两个工单合并计数。全部Python语法/≤300行、shell语法、120项实体移动清单验证通过。索引构建器读取既有索引、并发压测器mock响应重复运行通过（不代表真实HTTP压力测试，不作为QPS数值）。完整日志与清单位于外部备份`baseline/01-02-*`。
