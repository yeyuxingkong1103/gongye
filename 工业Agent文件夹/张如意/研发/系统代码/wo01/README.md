# 工单01 · 产业认知与架构规格书

**一句话能力**：把母胎产品解构为 4 大核心模块，盘点真实教学知识库 8 大目录 17 份文档 / 50 案例，定义 SCADA/ERP/EAM 接口契约与 LOTO 安全红线，产出 Mermaid 泳道图 + Agent 架构图。

**测试**：11 passed（`python -m pytest wo01/tests -q`，含 5 项四件套交付物断言）

**四件套强制交付物**（`wo01/deliverables/`，按 PDF 验收表格式交付）：
| # | 交付物 | 格式 | 要点 |
|---|---|---|---|
| 1 | 《母胎业务解构与 ROI 业务账核算报告》 | `.pdf` + `.xlsx` | 3 类角色/4 大痛点/4 大模块；6 大 ROI 锁定值 47m→3.2m、6.8h→2.6h、34%→81%、2.6d→1.3d、28%→9%、8w→6w |
| 2 | 《工业数据源盘点清册与 Scada-LTS 接口契约》 | `.xlsx` + `.json` | 8 目录 17 份建档+sha256_12；3 个 SCADA 接口的 Python/Curl 可执行用例与 Schema；ERP/EAM Mock |
| 3 | 《工业黑话与规范术语映射词典 V1.0》 | `.json` | **56 组**黑话↔术语↔故障码/元器件，双向可校验 |
| 4 | 《系统业务流程图与 Agent 架构技术规格书（PRD）》 | `.md` + `.pdf` | As-Is/To-Be 泳道图、LangGraph 架构图、六要素 JSON Schema、LOTO 红线 |

**降级清单**：
- ⚠️ Scada-LTS 真实部署 + 运行截图：本机无 Java/Maven，未实测；仅交接口契约与 Mock 工具。
- ⚠️ 母胎 12000 份 / 3.2 万台 / 1400 技师 / ERR04 案例14：母胎设定，非教学语料，标 MOCK。

详见 `docs/01-设计与实现.md`、`docs/02-测试结果.md`、`data/artifacts/wo01_analysis.json`、`deliverables/manifest.json`。
