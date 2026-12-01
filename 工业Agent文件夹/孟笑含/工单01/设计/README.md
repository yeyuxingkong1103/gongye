# 工单01 交付目录说明

> 项目：人工智能 NLP-工业制造-工业设备故障智能诊断与工单管理 Agent（工单01：产业认知）
> 目录约束：**只允许五个文件夹** —— 设计 / 研发 / 测试 / 优化 / 部署

---

## 一、目录职责与内容

### 1. 设计（技术架构、流程图、思维导图、接口文档）

| 子目录/文件 | 内容 |
|---|---|
| `技术架构/技术架构说明.md` | 六层架构、LangGraph 状态机、节点契约、置信度公式、三路由判定 |
| `流程图/业务流程图.md` | 模块地图、To-Be 跨角色泳道图、诊断时序图、LOTO 拦截流程、数据飞轮 |
| `思维导图/思维导图.md` | 全局思维导图（Mermaid mindmap） |
| `接口文档/接口文档.md` | Scada-LTS / ERP / EAM 五个工具的入参出参与降级策略、错误码 |
| `接口文档/contracts/*.json` | 12 个契约文件（Schema + Example + Mock） |
| `接口文档/系统业务流程图与Agent架构技术规格书PRD.md` / `.pdf` | 交付物 4 |
| `接口文档/母胎产品业务解构与ROI业务账核算报告.xlsx` / `.pdf` | 交付物 1 |
| `接口文档/工业数据源盘点清册与接口契约.xlsx` | 交付物 2 |
| `接口文档/工业黑话与规范术语映射词典V1.0.json` | 交付物 3（41 条） |

### 2. 研发（只存代码）

| 子目录 | 文件 | 作用 |
|---|---|---|
| 根 | `config.py` | 全仓唯一路径配置（五文件夹定位） |
| `交付物生成/` | `build_contracts_scada.py` / `_erp.py` / `_eam.py` | 生成 12 个契约 JSON |
| | `build_inventory_xlsx.py` + `inventory_data.py` | 生成数据源盘点清册（8 目录 17 篇） |
| | `build_dictionary.py` + `dictionary_data.py` | 生成黑话词典（41 条） |
| | `build_roi_xlsx.py` / `build_roi_docx.py` | 生成 ROI 报告（6 项指标，公式化） |
| | `md2docx.py` / `to_pdf.py` | PRD 转 Word、Word/Excel 转 PDF（Word COM） |
| `接口验证/` | `verify_interfaces.py` | 接口可执行验证（`--mode local/scada/all`） |
| `交付物校验/` | `validate_deliverables.py` | 四项交付物红线总校验 |
| `测试/` | `run_tests_and_capture.py` / `capture_extra.py` | 执行测试用例并截图 |
| `runtime/` | （生成物暂存，非代码） | 报告 xlsx/docx/pdf、PRD docx/pdf |

### 3. 测试（截图，多张）

- `截图/T1~T6*.png` 6 张：全量校验、离线接口验证、SCADA 联调降级、部署脚本语法、目录结构、契约清单
- `测试报告.md`：用例表、逐项结论、已知限制

### 4. 优化（优化措施 md）

- `优化措施.md`：现状问题 → 措施 → 量化预期 → 落地优先级
- `改进记录.md`：本次实施中已完成的 10 项改进（可复核）

### 5. 部署（安装 / 启动 / 结束脚本）

- `安装脚本.ps1`：Python 依赖、目录检查、Docker 与镜像准备（幂等）
- `启动脚本.ps1`：重建交付物 → 转 PDF → 同步到 设计 → 全量校验 → 启动 Scada-LTS
- `结束脚本.ps1`：停止容器（可选清数据卷）、清理临时文件
- `scada/docker-compose.yml`：MySQL + Scada-LTS 编排（先库后应用）

---

## 二、一键执行顺序

```powershell
# 在仓库根目录（工单01）执行
powershell -ExecutionPolicy Bypass -File 部署\安装脚本.ps1     # 一次性
powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1     # 每次开工
powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1 -SkipScada   # 无 Docker 时（跳过容器）
powershell -ExecutionPolicy Bypass -File 部署\结束脚本.ps1     # 收工
```

---

## 三、口径声明（答辩要点）

1. **17 篇 ≠ 12,000 份**：17 篇是技术验证数据底座，12,000+ 份是客户存量规模，二者不同量纲，禁止混用。
2. **ROI 数据**：6 项基线/目标取自母胎案例页（客户案例口径），本项目不做二次承诺。
3. **Scada-LTS 接口差异**：工单要求的 `events/search?acknowledged=&alarmLevel=` 由网关 Adapter 暴露，原始接口为 `/api/point_value/getValue/{xid}`、`/api/events/*`。
4. **备件编码**：原表无物料编码，按 `SP-{大类}-{小类}-{序号}` 自定义，型号作双主键。
5. **测点 xid**：仓库无点表，按 `<系统>_<设备>_<测点>` 自定义，契约先行、建点后置。
6. **Scada-LTS 截图**：本次受 Docker Hub 网络限制未完成真实联调，已如实记录在 `测试/测试报告.md §四`。
