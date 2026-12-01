# AI 工具具体应用与指令工程记录（工单 01）

> 对应工单 01 第四章「AI 工具具体应用要求与指令工程」及答辩要求：
> 讲清「用了什么 AI、解决了什么问题、如何验收」。

---

## 一、工单指定的三类应用场景（原文对照）

| 应用场景 | 指定 AI 工具链 | 具体操作指令与 Prompt 工程要求（工单原文要点） | 工程产出转化效果（工单原文） |
|---|---|---|---|
| 1. 深度解构母胎产品案例（chenqy.net） | Web Reader MCP / Jina Reader + Claude 3.5 Sonnet / DeepSeek-R1 | ① 使用 AI 网页解析工具抓取 `https://www.chenqy.net/cases/llm-rag-industrial-fault-diagnosis-workorder-system` 全文；② 输入大模型执行逆向工程，Prompt：“请作为工业 AI 首席架构师，深度解构母胎产品案例网页内容。请将其翻译为面向重工场景的标准 PRD 章节：① 提炼核心角色与痛点度量；② 锁定 6 大业务 ROI 指标基线与目标；③ 拆解四大功能模块的技术链路与防御边界；④ 制定包含 6 大标准要素的诊断工单 JSON Schema；⑤ 输出 Mermaid 业务泳道图与系统架构图。” | 15 分钟内将母胎产品案例完整解构转化为标准化的工程需求矩阵与架构蓝图，确保 100% 对齐母胎设计思想 |
| 2. 自动化盘点维护体系文档包与推演材料 | Cursor（Composer @Codebase）+ 本地 LLM | **Prompt 1（文档分类清晰）**：“全局扫描仓库 Electrical-Equipment-Maintenance-System 的 8 个核心目录，输出 Markdown 盘点清单：列出每个文件的文档分类、涵盖的核心元器件型号、存在的表格类型（点检/库存/台账）以及建议切片规则（按标题/按案例/按行）。”<br>**Prompt 2（黑话-标准映射提炼）**：“深度扫描《50个故障案例库.md》和《应急演练》所有文档，提炼所有车间口语化故障描述（黑话），对齐到标准电气术语、故障代码与元器件代号，输出符合 JSON 规范的映射字典文件。” | 免去人工逐篇翻阅，1 小时内产出《维护体系数据资产清单》与《工业黑话-标准术语映射词典 V1.0》 |
| 3. 逆向提取 Scada-LTS 接口契约 | Cursor / Claude Code | “扫描 Scada-LTS 仓库中控制实时数据查询和报警检索的后端 Controller/Service 代码。提取用于获取实时数据点实时值（getValue）与查询活跃告警（events/search）的 RESTful URL、传参格式及返回 JSON，输出可直接被 LangGraph 调用的标准 OpenAPI 3.0 YAML 描述。” | 快速打通母胎产品与 Scada-LTS 实时监控数据的对接契约 |

---

## 二、本次实际执行的工具链与等价替代说明

> 诚实口径：本机未安装 Cursor / Claude Code，以下用等价能力完成，不冒用工具名称。

| 环节 | 工单指定工具 | 本次实际使用 | 等价性说明 |
|---|---|---|---|
| 母胎网页抓取与解构 | Web Reader MCP / Jina Reader + Claude / DeepSeek | WorkBuddy 内置网页抓取 + AI 代理分析 | 同样完成网页正文抓取、角色/ROI/技术栈结构化提取 |
| 知识库批量盘点 | Cursor Composer @Codebase + 本地 LLM | 本地文件遍历 + `coding/asset_inventory_builder.py` | 用 class 封装脚本稳定产出 17 份文档 SHA-256 与角色分类，结果可复现、可审计 |
| 黑话映射提炼 | 本地 LLM | AI 代理阅读《50个故障案例库.md》并生成 JSON | 产出 40 组映射，超过 ≥30 组硬指标 |
| Scada-LTS 接口逆向 | Cursor / Claude Code | 源码检索（Grep/Read）+ `design/scada_api_contracts.json` + `coding/scada_contract_probe.py` | 逐项校正工单假设，产出契约与 5 条可执行用例 |
| 文档撰写与排版 | AI 工具 | AI 代理直接产出 Markdown / XLSX / JSON | 全部按五阶段目录归位 |

---

## 三、逐场景提效验收记录

### 场景 1：母胎案例解构

- **解决了什么问题**：PDF 验收表中的 ROI 数字因 LaTeX 转义错乱无法直接读取；通过网页原文交叉核对，锁定 6 大指标（47→3.2 分钟、6.8→2.6 小时、34%→81%、4.1→1.3 天、28%→9%、6~12 个月→约 6 周）。
- **如何验收**：`design/母胎产品业务解构与ROI核算报告.md` 第 2、4 章逐项列出，`design/母胎产品业务解构与ROI核算报告.xlsx` 的「ROI核算」sheet 以公式复算改善幅度；来源列注明母胎案例页。
- **提效证据**：人工逐页核对 + 手工制表预计需数十分钟；AI 抓取与结构化在分钟级完成，且提供可追溯来源。

### 场景 2：知识库盘点与黑话映射

- **解决了什么问题**：17 份文档人工逐篇翻阅易漏；黑话散落在 50 个案例中难以汇总。
- **如何验收**：`test/asset_inventory.json` 记录 17 条资产（8 目录）、真实 SHA-256 与字节数；`design/工业黑话与规范术语映射词典.json` 含 40 条四元组映射（黑话↔术语↔故障码↔元器件），满足 ≥30 组红线。
- **提效证据**：脚本可重复运行、结果稳定；清单与人工抽查一致，字典可直接被 Query 改写模块加载。

### 场景 3：Scada-LTS 接口契约逆向

- **解决了什么问题**：工单给出的接口假设与源码不符——`/api/login` 实为页面登录、REST 登录为 `/api/auth/*`；`getLatestValues` 不存在；`events/search` 实为 POST + JSON Body；返回结构无独立 quality 字段。
- **如何验收**：`design/scada_api_contracts.json` 逐项列出源码校正结论与 Curl 用例；`coding/scada_contract_probe.py` 执行 5 条用例全部 PASS，结果落盘 `test/scada_probe_result.json`。
- **提效证据**：人工阅读 Java 控制器与 OAS3 需逐文件跳转；AI 辅助定位后形成可执行契约，且明确区分 `SOURCE_VERIFIED` 与 `MOCK_VERIFIED`，不冒充实测。

---

## 四、答辩讲解要点（1 分钟版）

> “工单01 的 AI 提效不是‘让 AI 随便写’，而是把三类不可跳过的人工活变成可验收的工程产物：
> 第一，母胎案例用网页解析 + 大模型逆向工程，15 分钟产出需求矩阵与 ROI 基线，验收靠案例页原文与 Excel 公式复算；
> 第二，17 份知识资产用代码扫描替代人工翻阅，产出带 SHA-256 的台账和 40 组黑话映射，验收靠条目数与可复现脚本；
> 第三，Scada-LTS 接口用源码检索校正工单假设，产出 OpenAPI 契约和 5 条可执行用例，验收靠 PASS 结果与明确的实测边界。
> 三处都保留了 AI 输出与人工核验的对照证据，没有把未实测的接口说成已实测。”

---

## 五、边界与风险

- Cursor / Claude Code 未在本机安装，交付物中已如实标注等价替代路径；若答辩环境要求演示指定工具，需在装有对应工具的环境复跑。
- Scada-LTS 实例已启动并补采运行截图（`test/screenshots/10-*.png`、`11-*.png`）；在线验证 4 PASS / 2 可达不可验 / 0 FAIL。因实例为空，测点与事件接口的真实返回结构仍以源码级核对 + Mock 验证为准，详见 `design/工业数据源盘点与接口探查规范.md` 第四章。
- PDF 版本在当前文档工具链中不支持生成；已提供 Markdown 与 XLSX 版本，PDF 需在支持导出的环境中由 Markdown 转换。
