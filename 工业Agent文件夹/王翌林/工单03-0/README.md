# 工单03-0 · 工业设备故障智能诊断与工单管理 Agent

> 工单类型：智能化实现型｜覆盖子工单 03-1 ~ 03-4 并完成端到端综合验收
> 场景：港口门机主起升汇川变频器 `ERR04`，一线技师提问"分析原因、要换什么备件、安排维修人员"

本仓库不是聊天机器人，而是一条可运行、可验收的工业 AI Agent 链路：
**多模态知识工程 → 混合检索 + 知识图谱 → 多源证据诊断 → 安全红线 → EAM/ERP 业务闭环 → 知识飞轮**。

---

## 一、15 个业务动作（工单03-0 §5.1）

| # | 动作 | 实现位置 |
|---|---|---|
| 1 | 解析文档与故障案例 | `knowledge/inventory.py`、`parser.py`、`extractor.py` |
| 2 | 识别故障/部件/备件关系 | `knowledge/extractor.py`、`graph/kg.py` |
| 3 | 口语转标准故障描述 | `retrieval/jargon.py` |
| 4 | Dense + BM25 双路检索 | `retrieval/hybrid.py`、`bm25.py` |
| 5 | RRF + Reranker 输出 Top-3 | `retrieval/fusion.py`、`reranker.py` |
| 6 | 通过图谱取故障关系 | `graph/kg.py` |
| 7 | 调 SCADA 实时测点/告警 | `diagnosis/scada.py` |
| 8 | 综合知识库/图谱/现场数据诊断 | `diagnosis/engine.py` |
| 9 | 输出候选根因/置信度/证据 | `diagnosis/confidence.py`、`engine.py` |
| 10 | 执行 LOTO 安全红线校验 | `diagnosis/safety.py` |
| 11 | 输出标准诊断 JSON | `common/schema.py` |
| 12 | 自动生成 EAM 维修工单 | `workorder/eam.py` |
| 13 | 查 ERP 库存并智能派工 | `workorder/inventory.py`、`dispatch.py` |
| 14 | 维修反馈/专家审核/完工 | `workorder/feedback.py` |
| 15 | 新案例沉淀并更新知识/图谱/评测集 | `workorder/flywheel.py` |

## 二、目录结构

```
工单03-0/
├── configs/                     # 实验配置（检索参数、Agent 参数）
├── data/
│   ├── knowledge/               # 8 大目录 18 份工业文档（含 ERR04 专题）
│   ├── dictionary/              # 63 条工业黑话映射词典
│   ├── integration/             # SCADA 点表/契约、ERP/EAM Mock、技师池
│   ├── raw/                     # 电气原理图 SVG、跨页表格样本
│   ├── eval/                    # 黄金测试集、诊断用例、验收结果
│   ├── index/                   # chunks / vectors / knowledge_items
│   ├── graph/                   # graph.json + graph.cypher（Neo4j 导入）
│   └── store/                   # SQLite / 文档库 / 会话 / 审计（适配器）
├── src/indus_agent/
│   ├── common/                  # config/schema/tracing/storage/embedding/text
│   ├── knowledge/               # 盘点/解析/图纸识别/抽取/切块/索引
│   ├── retrieval/               # 黑话/BM25/融合/重排/混合检索
│   ├── graph/                   # 知识图谱构建、查询、Cypher 导出
│   ├── diagnosis/               # SCADA/安全/置信度/诊断状态机
│   ├── workorder/               # ERP/派工/EAM/反馈/飞轮/MCP/闭环
│   └── api/                     # FastAPI 服务
├── 研发/web/streamlit_app.py         # 验收演示台
├── scripts/                     # 建库/评测/验收/压测/报告
├── tests/                       # pytest
├── deploy/                      # 安装/启动/停止（Linux shell）
├── jmeter/                      # JMeter 压测计划
└── docs/                        # 设计、接口、验收报告、看板、截图
```

## 三、快速开始

```bash
cd 工单03-0
bash 部署/deploy/install_env.sh                 # venv/conda + 依赖 + 模型检查
source .venv/bin/activate
export WO3_EMBED_MODEL=$HOME/models/bge-large-zh-v1.5

python 研发/tools/make_assets.py                # 生成图纸/跨页表格样本
python 研发/scripts/build_all.py                # 盘点→抽取→切块→图谱→向量库（约数分钟）
python 优化/scripts/eval_retrieval.py           # 三策略 × 四模式 Hit@3 对照
python 测试/scripts/run_acceptance.py           # 15 动作 + 15 指标 + 9 否决项
python 测试/scripts/generate_report.py          # 生成 PDF 报告与截图
```

启动服务：

```bash
bash 部署/deploy/start_all.sh    # API: http://localhost:8030/docs  UI: http://localhost:8530
bash 部署/deploy/stop_all.sh
```

## 四、核心接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/diagnose` | 输入技师口语，返回六要素诊断 JSON + 证据链 |
| POST | `/api/v1/e2e` | 诊断→ERP→派工→建单→反馈→审核→飞轮全链路 |
| GET | `/api/v1/workorder/{id}` | 工单详情 |
| GET | `/api/v1/workorder/{id}/trace` | 诊断-审批-派工-执行全链路追溯 |
| POST | `/api/v1/workorder/{id}/approve` | 主管确认派工（写操作需审批） |
| GET | `/api/v1/tools` | MCP 工具清单（name/description/inputSchema） |
| GET | `/api/v1/metrics` | 验收指标 |

完整接口文档见 [设计/docs/API.md](设计/docs/API.md)。

## 五、关键设计取舍

1. **MinerU / Qwen-VL 可插拔**：离线环境用 `SvgSymbolRecognizer` 读取矢量图文字层，接口与视觉模型一致；图纸识别 39/40 = 97.5%，污损符号进人工复核。
2. **存储适配器**：MySQL/MongoDB/Redis 未部署时使用 SQLite/文档库/TTL 缓存，字段语义一致，并在 `storage_meta.json` 标注 backend，绝不伪装成真实服务。
3. **Neo4j**：本机未部署，使用 NetworkX 查询并导出 `graph.cypher`，可直接导入真实 Neo4j。
4. **SCADA**：真实 Scada-LTS 不可达时自动降级 Mock，所有测点 `data_status=MOCK`；诊断置信度因此扣分，不编造实时值。
5. **Reranker**：本地无 bge-reranker 权重时使用规则精排并标记 `reranker_status=rule_reranker`；强制故障时降级为 RRF（`fallback`），链路不中断。
6. **业务系统**：ERP/EAM 全部为契约一致的 Mock，响应 `stock_data_status=MOCK`，写操作强制审批。

## 六、验收产物

- `测试/data/eval/acceptance_result.json`：15 指标 / 15 动作 / 9 否决项原始结果
- `测试/docs/验收报告.md`、`测试/docs/验收看板.html`
- `测试/docs/WO-003-0-REPORT.pdf`：综合报告
- `docs/images/*.png`：API/看板/工作台截图
- `优化/docs/检索优化分析报告.md`：三种切块与四种检索模式对照

本次实测（2026-11-27）：**15/15 指标通过、15/15 动作执行、9/9 否决项通过**。
关键数值：混合检索 Top-3 **93.33%**（基线 78.10%，提升 15.2pp）、诊断准确率 **94.44%**
（18 例）、黑话映射 **100%**、图纸识别 **97.5%**、知识飞轮沉淀 **20/20**、
HTTP 压测 **67.3 QPS / P95 78ms / 错误率 0**（5 并发，缓存命中场景）。

## 七、已知边界

1. 本机无 GPU，bge-large 为 CPU 推理；QPS 指标低于 GPU 生产环境。
2. 未接入真实 LLM（无 API Key），根因归纳采用"知识图谱 + 检索证据 + 规则融合"，输出结构与接入 LLM 时一致；`MODEL_PROMPT_MATRIX.md` 预留模型/提示词版本位。
3. ERP/EAM/SCADA 为 Mock 契约实现；真实环境只需替换 `workorder/inventory.py`、`eam.py`、`diagnosis/scada.py` 的传输层。

## 实体重组后的资产与真实验收范围（2026-11-30）

| 类别 | 现有资产与位置 | 本次复核及缺项 |
|---|---|---|
| 设计 | `设计/docs/`：需求背景、架构、接口；图表源文件随设计归档 | 仅修改现有文档导航，没有新增 Markdown |
| 研发 | `研发/src/`：业务实现；`研发/资产/`：只读知识、输入与契约 | 配置类统一定位工单根；持久 `data/` 与日志原位保留，不复制数据库 |
| 自动化测试 | `测试/tests/` 与 `测试/data/` 黄金集 | 使用 `/home/dabaie/.venvs/w02/bin/python` 运行迁移前后 pytest；不是独立 unittest/pyunit 运行记录 |
| 人工测试 | `测试/docs/` 的用例/验收报告与既有图像 | 未新增人工签字、浏览器交互录像或真实桌面截图；既有图像不证明本次人工实测 |
| 性能与压力 | `优化/scripts/`、`优化/jmeter/`、`优化/data/eval/` 的历史性能JSON | JMeter `.jmx` 是方案，不是 JTL/HTML 实测证据；本次未运行压力测试，未产生新的 QPS/P95 |
| 部署 Linux / conda / CUDA | `部署/deploy/`：安装、CUDA检测、启动、停止；`部署/requirements.txt` 与 `部署/configs/` | 仅检查 Shell 语法和路径；未重装依赖、创建 conda 环境、验证 CUDA、启停后台服务，无本次安装/启停截图 |

运行测试：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=研发/src /home/dabaie/.venvs/w02/bin/python -m pytest 测试/tests -q -p no:cacheprovider`。

逐文件旧新路径与迁移前后原始日志在外部备份：
`/home/dabaie/五目录迁移备份-20261130-193624/baseline/03-base-moves.json`、`工单03-*-before.log`、`工单03-*-after.log`。

现有验收看板与 `测试/docs/images/acceptance_dashboard.png` 为历史交付资产，未在本次重新渲染；真实终端 pytest 截图、独立 pyunit 记录、JMeter 运行截图与 Linux/conda/CUDA 安装启停截图仍缺。
