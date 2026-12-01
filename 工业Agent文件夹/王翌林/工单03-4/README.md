# 工单03-4：智能工单生成、ERP/EAM 集成与业务闭环

在 **工单03-3 故障诊断 Agent** 之上补齐「诊断之后」的工程闭环：
诊断 JSON → 标准维修工单 → ERP 备件核查 → EAM 资质派工（主管 HITL）→
维修反馈与专家审核 → 知识沉淀（向量库 + 图谱 + 版本回滚）→ MCP 工具化。

贯穿案例：港口门机主起升变频器 `ERR04` 过流；同时覆盖「本地缺件（IGBT 库存 0）」
与「库存可满足（G120）」两条链路。

## 交付物导航

| 交付物 | 位置 |
|---|---|
| 设计说明（架构 / 六任务设计 / 流程图 / 思维导图 / 字段映射） | [设计/docs/设计说明.md](设计/docs/设计说明.md) |
| HTTP 接口文档（Request / Response） | [设计/docs/API.md](设计/docs/API.md) |
| 测试报告（pytest / 压测 / ERP p95 / 截图） | [测试/docs/测试报告.md](测试/docs/测试报告.md) |
| 测试用例清单（79 条） | [测试/docs/测试用例.md](测试/docs/测试用例.md) |
| MCP vs 硬编码对比报告 | [优化/docs/MCP对比报告.md](优化/docs/MCP对比报告.md) |
| 部署运维手册（conda / CUDA / 启停 / 验证） | [部署/docs/部署说明.md](部署/docs/部署说明.md) |
| 工程化规范（Git / 分支 / PR / 契约 / 迁移） | [设计/docs/工程化规范.md](设计/docs/工程化规范.md) |
| PR 记录（4 个功能 PR） | [设计/docs/PR记录.md](设计/docs/PR记录.md) |
| 验收报告（逐条红线核验） | [测试/docs/验收报告.md](测试/docs/验收报告.md) |
| 工具契约（6 个 MCP 工具） | [contracts/tools/](设计/contracts/tools/) |
| 数据库迁移 | [migrations/ ](部署/migrations/) |
| 图表与人工截图 | [设计/docs/images/](设计/docs/images/) |

## 快速开始（离线可运行）

```bash
# 1) 安装（conda 可选；无 conda 用系统 Python）
bash 部署/install_env.sh

# 2) 启动 API（默认 127.0.0.1:8034）
bash 部署/start_all.sh

# 3) 健康检查 / 库存查询 / 闭环演示
curl -s http://127.0.0.1:8034/health | python3 -m json.tool
curl -s "http://127.0.0.1:8034/api/v1/spares/query?part_no=SP-INV-IGBT-03&site_id=华东" \
  | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8034/api/v1/demo/closed-loop \
  -H 'Content-Type: application/json' -d '{"scenario":"success"}' | python3 -m json.tool

# 4) 停止
bash 部署/stop_all.sh
```

默认未配置 MySQL / Redis / MongoDB，全部自动降级为 **SQLite / 进程内 TTL / JSONL**，
并在 `storage_meta` 与接口响应显式标注；ERP / EAM / SCADA 为 Mock，
所有数据带 `data_status=MOCK`，不冒充真实系统。

## 目录结构

```text
工单03-4/
├── configs/
│   ├── schema/          # 工单 / 反馈 / 知识案例 JSON Schema
│   ├── mock/            # 诊断样本、ERP 备件、EAM 技师、知识基线
│   └── golden/          # 工具选择 21 条、知识回归 3 条
├── contracts/tools/     # 6 个 MCP 工具契约（name/description/inputSchema/审批）
├── migrations/          # MySQL 版本化迁移
├── src/wo034/
│   ├── common/          # 配置、工具、错误码、存储、RBAC、事件
│   ├── workorder/       # Schema、映射、生成、状态机、服务
│   ├── erp/             # ERP Mock、异步客户端、备件工具、指标
│   ├── eam/             # 技师匹配、审批、EAM 客户端、派工服务
│   ├── feedback/        # 反馈校验、专家审核
│   ├── knowledge/       # 蒸馏、向量、图谱、版本、回归、回滚
│   ├── mcp/             # 注册中心、路由、JSON-RPC Server、对比评测
│   ├── orchestrator/    # Runtime 装配 + 端到端闭环
│   └── api/             # FastAPI 服务
├── scripts/             # 评测、压测、图表、截图、MCP stdio、迁移
├── tests/               # 79 条 pytest
├── 部署/              # install / start / stop / .env / conda
├── jmeter/              # JMeter 压测计划
├── data/eval/           # 评测与压测结果 JSON
└── docs/                # 设计与验收文档、图表、截图
```

## 关键指标（本机实测）

| 指标 | 结果 | 来源 |
|---|---|---|
| pytest | **79 passed**（16.3s） | `python3 -m pytest` |
| 业务闭环 | 诊断→建单→ERP→派工→反馈→审核→知识 全链路通过 | `优化/reports/err04_closed_loop.json` |
| ERP 并发查询 p95 | **40.4 ms**（5 维度并发 / 单批） | `优化/reports/erp_perf.json` |
| 库存接口 HTTP 压测 | **519 QPS**，p95 71.3 ms，200/200 成功（20 并发） | `优化/reports/perf_report.json` |
| 工具选择准确率 | 硬编码 85.71% → **MCP 100%** | `优化/reports/mcp_comparison.json` |
| 参数正确率 | 硬编码 57.14% → **MCP 100%** | 同上 |
| 知识版本 | v0.1.1，Golden 回归 hit@3 = 1.0，支持回滚 | `优化/reports/knowledge_stats.json` |

## 测试与评测

```bash
python3 -m pytest                                   # 79 passed
python3 优化/scripts/run_eval.py                         # 闭环 / ERP / MCP / RBAC
bash 部署/start_all.sh && \
  python3 优化/scripts/perf_test.py --requests 200 --concurrency 20
bash 部署/stop_all.sh
python3 设计/scripts/make_diagrams.py                    # 设计图
python3 测试/scripts/make_screenshots.py                 # 人工截图
```

## 关键红线（已在代码与测试中落地）

- 诊断缺失、证据为空、首步非 LOTO 停电验电 → **拒绝建单**（`WorkOrderBlocked`）。
- ERP 超时/异常 → `stock_data_status=UNKNOWN` 且 **阻断自动派工**，绝不以默认库存继续。
- 缺件只生成 `DRAFT` 调拨草稿，**不提交、不扣库存**；提交需主管审批令牌。
- 派工先按资质/排班 **硬过滤**，再加权 `0.4S+0.3E+0.2W+0.1L`；越权指定未入围人员 → 拒绝。
- 所有 EAM 写操作必须经主管 **HITL 审批**并留痕（审批人/时间/结论/意见）。
- 未通过专家审核的工单 **不得进入知识库**；知识更新前建快照，回归失败自动回滚并入异常队列。
- MCP 写工具统一 `requiresApproval=true`，缺令牌一律拒绝；工具描述与返回值做注入清洗。


## 五目录实体交付与真实证据盘点（2026-11-30）

- **设计**：需求/架构/API、接口Schema、设计图与图源；**研发**：`研发/src`源码及只读运行配置/资产。
- **测试**：`测试/tests`自动化用例、`测试/golden`黄金集、测试/人工/验收文档及现有界面证据图。
- **优化**：`优化/scripts`评测和性能脚本、`优化/jmeter`压力计划、`优化/reports`既有JSON报告；报告是历史产物，不代表本次重新压测。
- **部署**：Linux安装/启停脚本、conda环境声明、环境变量示例及依赖；03-4另含SQL迁移。
- 根目录仅保留README、pytest发现配置与Git忽略配置；原位`data`持久状态、嵌套Git及缓存不迁移。

### 已有与缺项（不以生成图替代实测）

| 核验项目 | 已有材料 | 本次事实与缺项 |
|---|---|---|
| Python单元/接口测试 | `测试/tests`（pytest，不冒称unittest/pyunit框架） | 迁移前79例通过；迁移后结果见外部备份baseline日志 |
| 人工测试与界面截图 | `测试/docs/测试用例.md`、`测试/docs/测试报告.md`、`测试/docs/images/` | 保留历史图片；有浏览器截图及API响应渲染图，未重新采图，渲染卡不等于浏览器截图 |
| 测试运行截图 | 现有历史界面证据 | 缺少本次pytest终端截图及本次人工签字验收；本次只保存真实文本日志 |
| 压力性能/JMeter/QPS | `优化/jmeter/`、`优化/scripts/perf_test.py`、`优化/reports/` | 未运行本次压力测试；未新增JMeter GUI/结果截图或本次JTL，不把历史QPS当本次实测 |
| Linux/conda/CUDA安装启停 | `部署/install_env.sh`、`部署/environment.yml`、`部署/start_all.sh`、`部署/stop_all.sh` | 脚本含Linux与GPU检测；本次使用既有w02虚拟环境测试，未重装conda/CUDA，未做服务启停实测；缺相关本次截图 |
| 容器部署 | 未发现现成Dockerfile/compose | 未补造容器配置或容器启动证据 |

业务封装：03-3提示词构造、诊断评分、会话运行分别收口到`PromptBuilder`、`DiagnosisScorer`、`DiagnosisRunner`，保留既有导入入口；图节点和pytest/HTTP框架回调仍保留函数形式。03-4已有工单、ERP、EAM、反馈、知识与MCP职责类，沿用原有服务边界并补全遗漏的中文类说明。

迁移逐文件清单与真实测试日志：`/home/dabaie/五目录迁移备份-20261130-193624/baseline/03-memory-moves.json`及`工单03-4-before.log`、`工单03-4-after.log`。未操作8080/8084现有服务。

复核结果：迁移后初轮79例通过，后续未固定哈希种子的一轮出现1例检索排名断言失败（78通过），失败日志保留在`工单03-4-after.log`。现有向量实现使用Python进程随机化的`hash(token)`，本次未改检索算法；显式`PYTHONHASHSEED=0`后79例通过（`工单03-4-after-seed0.log`）。因此不将随机种子下排序稳定性描述为已解决。

同种子备份对照：使用原始备份`files/工单03-4`和迁移代码分别执行同一检索测试，`PYTHONHASHSEED=0..5`双方均通过，`PYTHONHASHSEED=6`双方均出现相同排名失败（见`03-4-hash-comparison.json`及逐轮日志）。证实该失败可在迁移前代码复现，并非本次移动造成；本次未扩大修改向量算法或持久索引。该Mock嵌入使用进程随机hash，现存跨进程索引也有向量空间不一致风险；后续改确定性哈希时必须从原案例文本重建向量索引，不能将新查询向量与旧索引直接混用。
