# 工业设备故障智能诊断与工单管理 Agent · 实训交付

> 对标母胎产品《基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统》，覆盖工单 01、02、03-0~03-4、04、05 共 9 个交付模块。
> 数据口径：教学知识库 8 大目录 17 份文档 / 50 个故障案例为 **REAL_KB**；ERR04/KM1/QF2/BF 等母胎短码与 88℃ 测点、ERP/EAM 响应为 **MOCK**，逐条标注，不伪装真实采集。
> 2026-12-02 更新：补拍 19 张前端真实运行截图；Scada-LTS 改为真实 Docker 部署口径；Docker daemon 已启动（工单04 Compose 仍未执行 up）。

## 📁 交付总入口（五阶段目录）

| 入口 | 说明 |
|---|---|
| **`设计/`** | 工单01 四件套、架构与接口、数据资产、Scada-LTS 本地部署说明 |
| **`研发/系统代码/`** | 可运行代码：9 个工单模块、统一平台、白盒、测试与脚本 |
| **`测试/`** | 总验收报告、评测结果、截图证据、黄金集 |
| **`优化/`** | 检索/知识工程/Agent 成本/质量改进实验与对照数据 |
| **`部署/`** | 启动前端、多端页面、部署与运维手册、发布记录、Webhook/CI |
| `部署/启动前端/总入口.html` | 可视化总入口（本地打开） |

> 源代码与测试位于 `研发/系统代码/`，下文命令均在该目录执行。

## 一、快速开始

```bash
# 以下命令在 研发/系统代码/ 目录执行
# 解释器（Windows）
set PY=C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe

# 1) 全量回归（9 个工单目录，121 项断言）
%PY% run_all_tests.py

# 2) 统一平台（自动挂载 9 个模块）
%PY% server/app.py            # http://localhost:8000 ；/api/health /api/meta

# 3) 工单02 白盒工作台（Streamlit）
%PY% -m streamlit run app_mvp_debugger.py --server.port 8501

# 4) 工单02 正式栈评测（bge-large + Milvus HNSW）
%PY% wo02/src/eval_official.py

# 5) 快速异步评测与缺陷报告（hash 对照）
%PY% scripts/eval_pipeline.py --concurrency 8
%PY% wo02/src/build_report.py

# 5) 质量门禁与本地 CI
%PY% wo05/src/eval_gate.py --dataset data/artifacts/wo02_golden.jsonl --mode full
%PY% scripts/run_ci.py
```

## 二、目录结构

```
研发/系统代码/（可运行代码根目录，对应五阶段中的“研发”）
├── common/            统一配置、embedding、检索、LLM、Mock 工具、Trace
├── server/            统一平台（自动扫描 woXX/api.py 的 META+router）
├── web/               平台前端（动态模块卡片）
├── configs/retrieval/ 工单03-2 三套检索实验超参
├── contracts/tools/   工单03-4 SCADA/ERP/EAM 工具契约
├── scripts/           eval_pipeline.py、run_ci.py
├── app_mvp_debugger.py 工单02 Streamlit 白盒工作台
├── wo01/              产业认知、数据盘点、架构 PRD（四件套 PDF/XLSX/JSON/MD）
├── wo02/              MVP RAG、黄金集、白盒、缺陷解剖报告
├── wo03-1/            多模态知识工程、锚点切块、图谱、manifest/快照
├── wo03-2/            混合检索、图谱增强、配置化实验
├── wo03-3/            诊断 Agent、安全/注入防护、多 Agent
├── wo03-4/            工单闭环、ERP/EAM、MCP stdio、契约、迁移
├── wo03-0/            15 动作端到端综合验收 + 9 条一票否决
├── wo04/              私有化部署方案、Docker、多端、压测、Webhook
├── wo05/              Trace、Badcase、RAG/Agent 评测、质量门禁
├── data/              knowledge(教学库) + artifacts(评测/报告证据) + golden_qa_v1.jsonl
├── docs/              总验收报告、过程证据（Git/CI）
├── requirements.txt   锁定依赖
└── .github/workflows/quality-gate.yml
```

## 三、关键实测指标（2026-12-01 首测；2026-12-02 复测）

| 工单 | 指标 | 实测 |
|---|---|---|
| 总回归 | pytest | **9/9 目录通过，121 项断言，0 skip/xfail** |
| 02 | 正式栈 Hit@3（bge-large + Milvus HNSW） | **0.78（78/100，78.0%±2.0% 区间内）**；严格 0.61（短码严格 37/40）；硬性失败 22%；真实 DeepSeek |
| 02 | 缺陷抓包 | 30 例（CODE_DRIFT 5 / CHUNK_BROKEN 14 / NO_ACTION 11），正式栈真实截图 + 真实 LLM |
| 02 | LLM 裁判（可选） | 100/100、0 错误；LLM 语义 Hit@3 0.58；缺陷 CODE_DRIFT 1 / CHUNK_BROKEN 27 / NO_ACTION 14；不替代确定性主指标 |
| 03-1 | 切块对比 Hit@3 | 固定 0.72 → 锚点 **1.00** / Parent-Child **1.00**；17 文档 manifest + 快照回滚 |
| 03-2 | 增强检索 | Hit@3 **0.78 → 0.94**（目标 ≥0.917）；MRR 0.683→0.785；Token **↓50%** |
| 03-3 | 诊断 Agent | Schema 合规 100%；注入 6 条成功率 **0**；低置信 <0.75 100% 转人工；多 Agent 2 次 Handoff |
| 03-4 | 工单闭环 | 六要素 18/18 合规；幂等通过；缺件预警+越权 4/4 拒绝；MCP 工具选择率 0.571→1.00；stdio Server 实测 |
| 03-0 | 综合验收 | 15/15 动作；9/9 一票否决通过；15/18 矩阵通过（3 项环境降级） |
| 04 | 部署/压测 | 本地 100 请求 p95 51ms（模拟口径）；Webhook 验签+幂等实测；3.2 倍并发**未验证** |
| 05 | 质量门禁 | Context Recall **0.7683** / Faith **1.0** / Relevance 0.4283；Agent 三率 1.0；安全 6/6；**PASS** |
| CI | 本地执行 | compileall → 9 工单回归 → 质量门禁 **全部 PASS**（`docs/过程证据/ci-local.log`） |
| 前端 | Playwright | **19 张**真实运行截图：平台 5 面板 + 9 模块路由问答 + 白盒 2 + 多端 2 + 总入口（`测试/截图证据/平台与多端-20261202/`） |

## 四、强制交付物索引（节选）

- 工单01：`wo01/deliverables/` 四件套（ROI 报告 PDF+XLSX、数据源清册 XLSX+JSON、56 组黑话词典、PRD MD+PDF）。
- 工单02：`wo02/src/mvp_rag/{official,vector_store,pipeline}.py`、`wo02/src/eval_official.py`、`data/golden_qa_v1.jsonl`、`wo02/docs/WO-002-REPORT.pdf/.xlsx`、`wo02/docs/白盒工作台-正式栈截图-标注.png`、`data/artifacts/{wo02_eval_official,wo02_official_run,wo02_llm_real_call}.json`。
- 工单03-1：`wo03-1/manifest.json`、`wo03-1/data/snapshots/{v1,v2}/`、`wo03-1_snapshot_rollback.json`。
- 工单03-2：`configs/retrieval/*.yaml`、`wo03-2/data/artifacts/wo03-2_compare.json`。
- 工单03-3：`wo03-3/src/multi_agent.py`、`wo03-3_architecture_comparison.json`、`MODEL_PROMPT_MATRIX.md`。
- 工单03-4：`wo03-4/mcp_server.py`、`wo03-4/mcp_client_demo.py`、`contracts/tools/*.yaml`、`wo03-4/migrations/001_init.sql`。
- 工单04：`wo04/docker/`、`wo04/src/webhook.py`、`wo04/docs/03-部署手册.md`、`04-运维手册.md`。
- 工单05：`wo05/src/eval_gate.py`、`wo05/docs/03-质量门禁接入CI.md`、`.github/workflows/quality-gate.yml`。
- 过程证据：`docs/过程证据/`（Git 日志、分支图、PR 记录、CI 日志）。

## 五、诚实降级清单（未实测项）

1. **Scada-LTS 已真实部署，测点为 MOCK**：Docker 官方 WAR v2.7.8.1（Tomcat 9 + MySQL 5.7）本地运行，真实登录/REST API HTTP 200；5 个测点为虚拟数据源生成，非现场采集。
2. **Qwen-72B / vLLM / FP16-FP8-INT4 / 并发 3.2 倍**：RTX4060 8GB 无法承载 72B；交付选型矩阵、量化方案、Compose/压测框架与本地模拟数字，不伪造 GPU 性能。工单02 的 bge-large-zh-v1.5 已本地部署并实测，与此项无关。
3. **工单04 Compose 未起容器**：Docker daemon 已启动（29.6.2），Scada-LTS/MySQL 容器运行；工单04 的 8 服务 Compose 未执行 `up`，未实测起容器。
4. **数据库**：MySQL/MongoDB/Redis/Neo4j 与独立 Milvus/Qdrant 集群未接入（SQLite/JSON/字典/内存图降级）；**工单02 已用 Milvus Lite 嵌入式 + HNSW/COSINE 落盘实测**，但不是独立集群。
5. **MinerU / Qwen-VL / OCR 未真跑**：教学库均为 Markdown，无真实图纸/跨页表格样例。
6. **GitHub Actions 未云端执行**：交付已同步共享仓库，但 workflow 位于学员子目录，非仓库根 `.github/workflows`；本地等价执行器真实跑通，日志在案；PR 为本地 Git flow 合并记录。
7. **多端商店上线未做**：单文件响应式前端覆盖 PC/PAD/手机，未打包上架。
8. **Ragas/Langfuse/LangSmith/OpenTelemetry 未接入真实平台**：以确定性代理实现并标注选型说明。
9. **Milvus Lite 是官方嵌入式版本，不是独立 Milvus/Qdrant 集群**；HNSW/COSINE 已实测。bge-large 权重 1.24GB 不入 Git；批量 100 条指标只评检索，真实 DeepSeek 仅在工作台留证。
10. **前端截图已完成补拍**：平台 5 面板、9 模块路由问答、白盒、多端与总入口共 19 张（真实运行，Playwright），见 `测试/截图证据/平台与多端-20261202/`。

详见 `docs/总验收报告.md` 与各工单 `docs/02-测试结果.md`。
