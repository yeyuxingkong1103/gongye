# 交付物总索引（工单01 + 工单02 + 工单03）

> **工单02 已完成**（MVP + 验证型）：最小运行闭环、白盒调试工作台、100 条黄金测试集、
> 基线量化（Hit@3 = 78.0% / 硬性失败 22.0%）、25 条 Badcase 抓包（三大缺陷齐全）、56 项验收自检全 PASS。
> 详见 **[`05_MVP最小闭环/工单02_MVP最小闭环交付说明.md`](05_MVP最小闭环/工单02_MVP最小闭环交付说明.md)**。
>
> **工单03 已完成**（智能化实现型，4 个子工单）：工业知识工程（17 源 + 7 多格式资产 / 跨页表头完整率 100% /
> 图纸符号召回 1.00 / 三方案 Hit@3 78.0%→79.0% / 存储验收 21/21 / Tag v0.1-03-1）、
> 混合检索（同 100 题 Dense-only 80.0%→86.0%，精确短码 95%→100%，回退 0 条；缓存 Token↓50%；
> Reranker 超时/重试/降级实测；注入绕过 0%；14 条未命中逐层归因 —— 9 条为题库标注与语料不匹配）、诊断 Agent（Schema 100% / Token↓57.01% / 注入绕过 0）、
> **03-4 工单闭环**（智能工单 Schema PASS / 幂等建单（重试+并发仍 1 行）/ 三层存储一致 / 5 类缺陷拦截；
> ERP 并发 4.4× + p95 + 超时降级「库存未知」阻断派工 + 未收录物料不虚构；EAM 派工 `0.35S+0.25E+0.20W+0.20L`
> + 资质硬过滤 + 未审批/跨基地 **403** + 12 个领域事件；维修回填与专家审核四动作 + 诊断偏差；
> 知识快照/增量/回归/**回滚**/异常队列；MCP 4 Server 8 工具 + 工具选择 **50%→100%**），
> 综合验收 **106 项 ALL PASS**（15 动作 + 9 一票否决）。
> 详见 **[`06_工单03_智能化实现/工单03_智能化实现交付说明.md`](06_工单03_智能化实现/工单03_智能化实现交付说明.md)**、
> **[`06_工单03_智能化实现/docs/工单03-4_工单闭环交付说明.md`](06_工单03_智能化实现/docs/工单03-4_工单闭环交付说明.md)**
> 与 **[`06_工单03_智能化实现/docs/工单03-1_知识工程交付说明.md`](06_工单03_智能化实现/docs/工单03-1_知识工程交付说明.md)**。

| 工单 | 内容 | 交付目录 | 一键复现 |
|---|---|---|---|
| 01 | 产业认知（业务解构/ROI、数据源盘点/接口契约、黑话词典、架构 PRD） | `01_`~`04_` | `python validate_deliverables.py`（见下文） |
| 02 | MVP + 验证（最小闭环、白盒工作台、黄金集、基线量化、缺陷抓包） | `00_代码/` + `05_MVP最小闭环/` | `run_mvp_pipeline.cmd` |
| 03 | 智能化实现（知识工程、混合检索、诊断 Agent、工单闭环、综合验收） | `06_工单03_智能化实现/` | `python run_all.py` |

### 工单03-4 快速开始

```powershell
cd "deliverables\06_工单03_智能化实现"
python -m src.tools_04.run                  # 03-4 工单闭环全流程
python -m pytest tests -q                   # 39 项单测（含工单 9 条用例）
python -m src.acceptance.run                # 综合验收（106 项 ALL PASS）
python scripts/demo_err04_closed_loop.py    # 业务闭环演示（答辩/截图）
python scripts/reset_03_4_state.py --run    # 重置状态后重跑
# 详见 docs\工单03-4_工单闭环交付说明.md
```

### 工单03 快速开始

```powershell
cd "deliverables\06_工单03_智能化实现"
python -m pip install -r requirements.txt
python run_all.py                    # 03-1 → 03-2 → 03-3 → 03-4 → 综合验收（约 60 秒）
# 验收报告：output\acceptance\acceptance_report.txt
```

> 优化措施逐条对照：[`06_工单03_智能化实现/docs/工单03_优化措施说明.md`](06_工单03_智能化实现/docs/工单03_优化措施说明.md)
> ｜部署与运维：[`06_工单03_智能化实现/docs/工单03_部署说明.md`](06_工单03_智能化实现/docs/工单03_部署说明.md)

### 工单02 快速开始

```powershell
cd "deliverables\00_代码"
python -m pip install -r requirements.txt
run_mvp_pipeline.cmd                  # 建库 → 黄金集 → 压测 → 抓包 → 校准 → 验收（全自动）
streamlit run app_mvp_debugger.py     # 白盒调试工作台 http://localhost:8501
```

---

# 工单01 交付物索引与复现说明
> 工单：人工智能NLP-工业制造-工业设备故障智能诊断与工单管理 Agent - 001
> 类型：产业认知（母胎产品解构、数据盘点与架构规格书制定）｜工时 2 人日
> 母胎产品：https://www.chenqy.net/cases/llm-rag-industrial-fault-diagnosis-workorder-system

---

## 一、交付清单（4 项，全部对齐工单「最低强制验收标准」）

| # | 交付物 | 文件 | 验收红线 | 状态 |
|---|---|---|---|---|
| 1 | 《母胎产品业务解构与 ROI 业务账核算报告》 | `01_母胎产品业务解构与ROI/母胎产品业务解构与ROI业务账核算报告.pdf` + `.xlsx` | 3 类角色 + 4 大痛点 + 6 项 ROI100% 对齐 | ✅ |
| 2 | 《工业数据源盘点清册与 Scada-LTS 接口契约》 | `02_数据源盘点与接口契约/工业数据源盘点清册与接口契约.xlsx` + `contracts/*.json` + `verify_interfaces.py` | 8 目录 17 篇建档 + 可执行验证 + ERP/EAM Mock | ✅ |
| 3 | 《工业黑话与规范术语映射词典 V1.0》 | `03_黑话术语映射/工业黑话与规范术语映射词典V1.0.json` | ≥30 组「黑话↔术语↔故障码↔元器件」 | ✅ 41 组 |
| 4 | 《系统业务流程图与 Agent 架构技术规格书（PRD）》 | `04_业务流程图与Agent架构PRD/系统业务流程图与Agent架构技术规格书PRD.md` + `.pdf` | 跨角色泳道图 + LangGraph 架构图 + 6 要素 JSON Schema | ✅ 7 张 Mermaid 图 |

---

## 二、ROI 6 项对齐结果（可复算）

| # | 指标 | 基线 → 目标 | 提升幅度 | 红线校准 |
|---|---|---|---|---|
| 1 | 故障原因定位时长 | 47 min → 3.2 min | ↓93.2% | ✅ |
| 2 | 设备平均修复时长 MTTR | 6.8 h → 2.6 h | ↓61.8% | ✅ |
| 3 | 一线技术员独立处置率 | 34% → 81% | ↑138.2% | ✅ |
| 4 | 工单平均流转周期 | 4.1 d → 1.3 d | ↓68.3% | ✅ |
| 5 | 重复性故障复发率 | 28% → 9% | ↓67.9% | ✅ |
| 6 | 新员工独立上手周期 | 6~12 月 → 6 周 | ↓84.4% | ✅ |

> xlsx 中「提升幅度」与「与红线偏差」均为 Excel 公式；校验行 `=SUMPRODUCT(ABS(I3:I8))` 必须等于 0。

---

## 三、一键复现（Windows / Python 3.12）

```powershell
cd "deliverables\00_数据与脚本"

# 1) 重新生成交付物 1（Excel + Word → PDF）
python build_roi_xlsx.py
python build_roi_docx.py
python to_pdf.py "..\01_母胎产品业务解构与ROI\母胎产品业务解构与ROI业务账核算报告.docx"

# 2) 重新生成交付物 2（契约 JSON + Excel）
python build_contracts_scada.py
python build_contracts_erp.py
python build_contracts_eam.py
python build_inventory_xlsx.py

# 3) 重新生成交付物 3（黑话词典）
python build_dictionary.py

# 4) 重新生成交付物 4（Markdown → Word → PDF）
python md2docx.py "..\04_业务流程图与Agent架构PRD\系统业务流程图与Agent架构技术规格书PRD.md" ^
                  "..\04_业务流程图与Agent架构PRD\系统业务流程图与Agent架构技术规格书PRD.docx"
python to_pdf.py "..\04_业务流程图与Agent架构PRD\系统业务流程图与Agent架构技术规格书PRD.docx"

# 5) 全量校验（ROI 红线 / 17 篇清单 / 词典 / PRD / 契约）
python validate_deliverables.py
```

### 接口契约离线验证（无需 SCADA 环境）

```powershell
python verify_interfaces.py --mode local
# 预期：4 个 Schema 校验 PASS、ERP 27 项物料、6 要素路由 auto_dispatch、缺件红线复现
```

### Scada-LTS 真实联调（需先 docker-compose up）

```powershell
python verify_interfaces.py --mode scada --base http://localhost:8080/Scada-LTS --user admin --pwd admin
```

---

## 四、脚本说明（`00_数据与脚本/`）

| 文件 | 作用 |
|---|---|
| `inventory_data.py` | 静态数据源清单（8 目录 17 篇，含字节数、切片规则、入库去向） |
| `dictionary_data.py` | 黑话语料表（41 条，逐条对应案例号） |
| `build_roi_xlsx.py` / `build_roi_docx.py` | 交付物 1 的 xlsx（6 Sheet，公式化）与 docx 报告 |
| `build_contracts_scada.py` / `_erp.py` / `_eam.py` | 交付物 2 的 11 个 JSON 契约（Schema + Example + Mock） |
| `build_inventory_xlsx.py` | 交付物 2 的 xlsx（5 Sheet：盘点/部署/SCADA/ERP/EAM） |
| `build_dictionary.py` | 交付物 3 的 JSON 词典 |
| `md2docx.py` / `to_pdf.py` | Markdown → Word → PDF（Word COM，Mermaid 保留为源码 + 图注） |
| `verify_interfaces.py` | 接口可执行验证（local 离线 / scada 真实联调 / all） |
| `validate_deliverables.py` | 四项交付物红线总校验，输出 `_validation_report.txt` |

---

## 五、口径声明（答辩要点，已在报告中逐条写明）

1. **教学 17 份 ≠ 母胎 12,000 份**：17 篇是「技术验证数据底座」（开源仓库 8 目录），12,000+ 份是客户存量真实规模。二者不是同一量纲，禁止混用。
2. **ROI 数据性质**：6 项基线/目标取自母胎案例页（客户案例口径），本项目不做二次承诺；金额测算为工程假设，已逐项标注来源。
3. **Scada-LTS 接口差异**：实际为 `/api/point_value/getValue/{xid}`、`/api/events/*`、`/api/alarms/list/ALARM_LEVEL_{level}.json`；工单要求的 `events/search?acknowledged=&alarmLevel=` 由网关 Adapter 统一暴露，差异已在 PRD §4 与 xlsx Sheet3 显式说明。
4. **备件编码**：仓库原表无物料编码，本项目按 `SP-{大类}-{小类}-{序号}` 自定义，并保留型号作双主键。
5. **Scada 测点 xid**：仓库无点表，xid 按 `<系统>_<设备>_<测点>` 规则自定义，需在 Scada-LTS 后台建点后联调（契约先行、数据后置）。
6. **Scada-LTS 运行截图**：部署步骤与判定标准见 xlsx `2-SCADA部署与探查` 的 S1~S7，截图需在 S4（登录首页）/S5（数据点列表）/S6（脚本输出）三处补入。

---

## 六、目录结构

```
deliverables/
├─ README.md                                  ← 本文件
├─ 01_母胎产品业务解构与ROI/
│   ├─ 母胎产品业务解构与ROI业务账核算报告.pdf
│   ├─ 母胎产品业务解构与ROI业务账核算报告.xlsx
│   └─ 母胎产品业务解构与ROI业务账核算报告.docx
├─ 02_数据源盘点与接口契约/
│   ├─ 工业数据源盘点清册与接口契约.xlsx
│   └─ contracts/
│       ├─ scada_point_value.schema.json / .example.json
│       ├─ scada_events_search.schema.json / .example.json
│       ├─ scada_points_mock.json
│       ├─ erp_spare_inventory.schema.json / .json
│       ├─ erp_spare_shortage_scenario.json
│       ├─ eam_schema_6elements.json
│       ├─ eam_workorder.example.json
│       └─ eam_technician_dispatch.schema.json / .json
├─ 03_黑话术语映射/
│   └─ 工业黑话与规范术语映射词典V1.0.json
├─ 04_业务流程图与Agent架构PRD/
│   ├─ 系统业务流程图与Agent架构技术规格书PRD.md
│   ├─ 系统业务流程图与Agent架构技术规格书PRD.pdf
│   └─ 系统业务流程图与Agent架构技术规格书PRD.docx
└─ 00_数据与脚本/                              ← 全部生成脚本 + 校验脚本
```
