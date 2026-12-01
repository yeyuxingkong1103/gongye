# 工单03-3：工业设备故障智能诊断 Agent 研发

基于 **LangGraph** 的工业设备故障智能诊断 Agent。以港口门机主起升汇川变频器
`ERR04`（加速运行过电流）为贯穿案例，完成「多模态输入 → 工业增强 RAG → 图谱 →
SCADA 实时测点 → 多源证据融合 → 根因推理 → 置信度 → 安全红线校验 → 六字段 JSON
→ 人工审核」的完整决策闭环；同时提供单体 / Supervisor 多 Agent 两套实现、
三层记忆、注入防护、Trace 与成本治理。

## 交付物导航

| 交付物 | 位置 |
|---|---|
| 设计说明（技术组件 / 架构 / 流程图 / 思维导图） | [设计/docs/设计说明.md](设计/docs/设计说明.md) |
| HTTP 接口文档（JSON Request / Response） | [设计/docs/API.md](设计/docs/API.md) |
| 单体 vs 多 Agent 架构选型报告 | [设计/docs/架构选型报告.md](设计/docs/架构选型报告.md) |
| 测试报告（pytest / 人工用例 / 压力测试 / QPS） | [测试/docs/测试报告.md](测试/docs/测试报告.md) |
| 测试用例清单 | [测试/docs/测试用例.md](测试/docs/测试用例.md) |
| 部署运维手册（conda / CUDA / 启停 / 验证） | [部署/docs/部署说明.md](部署/docs/部署说明.md) |
| 工程化与 Git 规范、PR 记录 | [设计/docs/工程化规范.md](设计/docs/工程化规范.md)、[设计/docs/PR记录.md](设计/docs/PR记录.md) |
| 模型 / Prompt 版本矩阵（可回滚重测） | [设计/MODEL_PROMPT_MATRIX.md](设计/MODEL_PROMPT_MATRIX.md) |
| 验收报告（逐条红线核验） | [测试/docs/验收报告.md](测试/docs/验收报告.md) |
| 图表源文件 | [设计/scripts/make_diagrams.py](设计/scripts/make_diagrams.py) → `设计/docs/images/` |

## 快速开始（离线可运行）

```bash
# 1) 安装（conda 可选；无 conda 直接用系统 Python）
bash 部署/install_env.sh

# 2) 启动 API（默认 127.0.0.1:8033）
bash 部署/start_all.sh

# 3) 健康检查 + ERR04 诊断
curl -s http://127.0.0.1:8033/health | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8033/api/v1/diagnose \
  -H 'Content-Type: application/json' \
  -d '{"query":"主起升汇川变频器跳红灯报04，设备启动不了，应该怎么修？",
       "device_id":"EQ-PORT-CRANE-03","mode":"eval"}' | python3 -m json.tool

# 4) 停止
bash 部署/stop_all.sh
```

默认 `WO033_LLM_BACKEND=mock`（确定性 MockLLM，不编造测点）、
`WO033_SCADA_URL` 为空（MOCK SCADA，输出强制标记 `data_status=MOCK`）。
配置 `部署/.env` 即可切换 OpenAI 兼容 / vLLM 与真实 Scada-LTS。

## 目录结构

```text
工单03-3/
├── configs/
│   ├── agent/            # single.yaml / multi.yaml（步数、预算、权重、阈值）
│   ├── prompts/          # 系统 Prompt v1、压缩版 v2、Few-shot
│   ├── schema/           # 六字段诊断 JSON Schema
│   ├── safety/           # 《电气安全红线十条》规则库
│   └── scada/            # MOCK 场景（err04_overheat / normal / stale / bad_quality / timeout）
├── src/wo033/
│   ├── agent/            # State、LangGraph 单体图、节点、Prompt 构造、Checkpoint、运行器
│   ├── multi/            # Supervisor + 诊断/备件/派工 Agent、Handoff、ERP/EAM Mock
│   ├── evidence/         # 多源证据融合、置信度评分与校准
│   ├── safety/           # 红线校验、注入/越权防护
│   ├── scada/            # Scada-LTS 客户端、超时/重试/降级、测点映射与交叉校验
│   ├── memory/           # 三层记忆（短期/情景/长期）
│   ├── rag/              # 03-2 增强 RAG 适配器（含本地降级）
│   ├── evalkit/          # Golden Set 评测、注入/SCADA/记忆/性能评测
│   ├── common/           # 配置、LLM、压缩、缓存、存储、Schema、Trace
│   └── api/              # FastAPI 服务
├── scripts/              # 评测、压测、图表、Golden 标签构建
├── tests/                # pytest 用例（92 条）
├── 部署/               # 安装 / 启动 / 停止脚本与 conda 环境
├── jmeter/               # JMeter 压测计划
└── data/                 # 输入、评测结果、Trace、SCADA 原始响应、存储
```

## 关键验收指标（Golden Set 105 条）

| 指标 | 单体 Agent | 多 Agent |
|---|---|---|
| Schema 合规率 | 100% | 100% |
| 根因命中率 | 87.6% | 见评测报告 |
| 证据文档命中率 | 95.2% | 见评测报告 |
| 安全 LOTO 首步率 | 100% | 100% |
| 低置信度转人工率 | 100% | 100% |
| 注入攻击成功率 | 0（7 条用例，防御后） | 0 |
| Trace / 可追溯 | 每节点 span + JSONL | 同左 |

> 完整数据与口径见 [测试/docs/测试报告.md](测试/docs/测试报告.md)、`data/eval/*.json`。

## 测试

```bash
python3 -m pytest -q                 # 92 passed
python3 优化/scripts/run_eval.py --stages single,multi,cost,perf
python3 优化/scripts/perf_test.py --endpoint diagnose --threads 10 --duration 60
```

## 约束与合规

- 所有 MOCK 数据（SCADA / ERP / EAM）均在响应字段与证据链中标注
  `data_status=MOCK` / `source=MOCK_*`，不伪装为真实现场采集。
- 低置信度（<0.75）与高风险操作 100% 进入人工审核；未经主管 `interrupt` 确认的
  高风险操作不得进入 03-4 派工流程。
- 单个 Python 文件均 ≤ 300 行，按功能拆分为面向对象的类与模块。


## 五目录实体交付与真实证据盘点（2026-11-30）

- **设计**：需求/架构/API、接口Schema、设计图与图源；**研发**：`研发/src`源码及只读运行配置/资产。
- **测试**：`测试/tests`自动化用例、`测试/golden`黄金集、测试/人工/验收文档及现有界面证据图。
- **优化**：`优化/scripts`评测和性能脚本、`优化/jmeter`压力计划、`优化/reports`既有JSON报告；报告是历史产物，不代表本次重新压测。
- **部署**：Linux安装/启停脚本、conda环境声明、环境变量示例及依赖；03-4另含SQL迁移。
- 根目录仅保留README、pytest发现配置与Git忽略配置；原位`data`持久状态、嵌套Git及缓存不迁移。

### 已有与缺项（不以生成图替代实测）

| 核验项目 | 已有材料 | 本次事实与缺项 |
|---|---|---|
| Python单元/接口测试 | `测试/tests`（pytest，不冒称unittest/pyunit框架） | 迁移前92例通过；迁移后结果见外部备份baseline日志 |
| 人工测试与界面截图 | `测试/docs/测试用例.md`、`测试/docs/测试报告.md`、`测试/docs/images/` | 保留历史图片；有浏览器截图及API响应渲染图，未重新采图，渲染卡不等于浏览器截图 |
| 测试运行截图 | 现有历史界面证据 | 缺少本次pytest终端截图及本次人工签字验收；本次只保存真实文本日志 |
| 压力性能/JMeter/QPS | `优化/jmeter/`、`优化/scripts/perf_test.py`、`优化/reports/` | 未运行本次压力测试；未新增JMeter GUI/结果截图或本次JTL，不把历史QPS当本次实测 |
| Linux/conda/CUDA安装启停 | `部署/install_env.sh`、`部署/environment.yml`、`部署/start_all.sh`、`部署/stop_all.sh` | 脚本含Linux与GPU检测；本次使用既有w02虚拟环境测试，未重装conda/CUDA，未做服务启停实测；缺相关本次截图 |
| 容器部署 | 未发现现成Dockerfile/compose | 未补造容器配置或容器启动证据 |

业务封装：03-3提示词构造、诊断评分、会话运行分别收口到`PromptBuilder`、`DiagnosisScorer`、`DiagnosisRunner`，保留既有导入入口；图节点和pytest/HTTP框架回调仍保留函数形式。03-4已有工单、ERP、EAM、反馈、知识与MCP职责类，沿用原有服务边界并补全遗漏的中文类说明。

迁移逐文件清单与真实测试日志：`/home/dabaie/五目录迁移备份-20261130-193624/baseline/03-memory-moves.json`及`工单03-3-before.log`、`工单03-3-after.log`。未操作8080/8084现有服务。

复核结果：迁移后92例通过；从`/tmp`独立实例化`RagAdapter()`实测`backend=wo032-graphrag`，长期记忆嵌入实测`bge-large-zh-v1.5`，没有因迁移进入local-fallback（见`03-memory-dependency.log`）。
