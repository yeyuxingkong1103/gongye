# 人工智能 NLP · 工业设备故障智能诊断与工单管理 Agent

9 个工单（工单01/02/03-0/03-1/03-2/03-3/03-4/04/05）对应的完整交付物，统一放在本目录。每个工单目录均包含 **设计 / 研发 / 测试 / 优化 / 部署** 五部分。

## 环境（来自 `D:\an\envs`）

- 统一运行环境：**`D:\an\envs\rag`**（Python 3.10，含 fastapi / langgraph / sentence-transformers / jieba / rank_bm25 / matplotlib / networkx / pymupdf 等）。
- 离线可跑：默认使用确定性哈希向量 + 模板 LLM（`farmind` 提供），无需下载大模型；生产态通过环境变量切换 BGE / vLLM / Qwen。

## 目录结构

```
工业设备故障智能诊断与工单管理Agent/
├── farmind/                     # 跨工单共享核心库（配置/模型/向量/切块/向量库/BM25/LLM/Trace/存储/评测/可视化/压测）
├── data/kb/                     # 知识库（8 大类 19 份 Markdown + ERR04 教学补充案例）
├── 工单1_产业认知与架构规格/      # 母胎解构、数据盘点、架构规格书
├── 工单2_MVP最小闭环/            # 固定切块 + 纯向量 RAG MVP + Streamlit 白盒台
├── 工单3_智能化总体集成/          # 03-0 四模块总集成 + 15 动作端到端验收
├── 工单4_多模态知识工程/          # 03-1 解析/切块/五元组图谱/分层存储
├── 工单5_混合检索与图谱增强/      # 03-2 黑话改写+Dense+BM25+RRF+Reranker+GraphRAG
├── 工单6_故障诊断Agent/          # 03-3 LangGraph 状态机+SCADA+证据融合+置信度+安全+记忆
├── 工单7_智能工单与ERP_EAM闭环/   # 03-4 工单+ERP+EAM 派工+状态机+MCP+知识飞轮
├── 工单8_私有化部署与推理加速/    # 04 vLLM/量化/容器/接口集成/多端/压测
└── 工单9_全链路监控与质量门禁/    # 05 Trace 监控+Badcase 治理+自动评测+质量门禁
```

每个工单 `研发/src/` 下的 Python 均：面向对象、按功能以 class 封装、含详细中文注释、**单文件 ≤ 300 行**。

## 工单与交付一览

| 工单 | 主题 | 测试 | 关键实测 |
|---|---|---|---|
| 1 | 产业认知 / 架构规格 / 数据盘点 / 接口契约 / LOTO | 14/14 | 9 分类 19 份文档；六要素 Schema；10 条安全红线 |
| 2 | MVP 通用 RAG | 10/10 | 纯向量基线 Hit@3 55.6%；QPS 峰值~2000 |
| 3 | 03-0 总集成（15 动作） | 7/7 | **15/15 动作 + 9/9 一票否决通过** |
| 4 | 03-1 多模态知识工程 | 13/13 | 并发解析 7.0x；切块 55.6%→86.7%→87.8% |
| 5 | 03-2 混合检索 | 8/8 | Hit@3 55.6%→**100%**；修复 40 Badcase；缓存 32x |
| 6 | 03-3 诊断 Agent | 12/12 | 六要素齐全；置信度 0.89；LOTO 首步；注入 0 成功 |
| 7 | 03-4 工单闭环 | 15/15 | ERP 缺件预警+调拨；资质派工；状态机；MCP 审批 |
| 8 | 04 私有化部署 | 13/13 | 选型/量化/中心边缘/容错/审计/Webhook/备份 |
| 9 | 05 监控与门禁 | 12/12 | 门禁 **PASS**；RAG 1.0/0.96/1.0；Agent 1.0 |

> 所有数字均为本机 `rag` 环境**实测**（Mock 推理）。真实 vLLM/GPU 性能须在目标硬件运行工单8 脚本后回填，未编造。

## 快速验证

```bash
# 在项目根目录，使用 rag 环境
set PYTHONIOENCODING=utf-8
D:\an\envs\rag\python.exe "工单2_MVP最小闭环\测试\run_tests_and_report.py"
D:\an\envs\rag\python.exe "工单9_全链路监控与质量门禁\测试\run_tests_and_report.py"
# 端到端 15 动作
D:\an\envs\rag\python.exe "工单3_智能化总体集成\研发\src\integration_pipeline.py"
```

每个工单的 `测试/run_tests_and_report.py` 会运行 pyunit 并生成 `测试/截图/*.png`；`测试/性能压测/perf_test.py` 生成 QPS/时延曲线与 `perf_report.json`；`部署/install.sh|start.sh|stop.sh` 为 Linux 部署脚本。

## Docker 说明（需你决定）

- **工单8** 包含完整 `docker-compose.yml / Dockerfile / nginx.conf`，但**未执行 Docker**。
- 不启用 Docker：用 `部署/install.sh` + `部署/start.sh` 本地模式即可。
- 需要容器化时告诉我，你确认后可执行 `USE_DOCKER=1 bash start.sh`。

## 诚实性说明

- SCADA 读数、ERP 库存、EAM 派工、LLM 回答在开发态均为 **Mock**，并统一标记 `data_status=MOCK`，不伪装真实生产。
- 基线/优化指标均在构造的 Golden Set（90 条，来源于知识库结构化内容）上实测得到。
- 生产 12000 份 vs 教学 19 份：以同一流水线横向扩展。
