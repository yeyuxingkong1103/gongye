# 工单03-1：工业多模态知识工程与产业知识资产构建

面向港口门机、变频驱动、PLC 控制等工业设备维护场景，把 8 大类维护文档、电气原理图、
跨页参数表与故障案例，加工为**可追溯、可检索、可推理的产业知识资产**，并为 03-2 故障诊断
与工单 Agent 提供知识底座。

## 交付物导航

| 交付物 | 位置 |
|---|---|
| 设计说明（技术组件/架构/流程图/思维导图） | [设计/docs/设计说明.md](设计/docs/设计说明.md) |
| HTTP 接口文档（JSON 请求/响应） | [设计/docs/API.md](设计/docs/API.md) |
| 数据资产盘点报告 | [设计/docs/数据资产盘点报告.md](设计/docs/数据资产盘点报告.md) |
| 切块策略 Hit@3 对比 | [优化/docs/切块策略对比.md](优化/docs/切块策略对比.md) |
| 测试用例与测试报告 | [测试/docs/测试用例.md](测试/docs/测试用例.md)、[测试/docs/测试报告.md](测试/docs/测试报告.md) |
| 验收报告 | [测试/docs/验收报告.md](测试/docs/验收报告.md) |
| AI 工具与 Prompt | [设计/docs/AI工具使用说明.md](设计/docs/AI工具使用说明.md)、`部署/configs/prompts.yaml` |
| 工程化与 PR 记录 | [设计/docs/工程化规范.md](设计/docs/工程化规范.md)、[设计/docs/PR记录.md](设计/docs/PR记录.md) |
| 部署说明 | [部署/docs/部署说明.md](部署/docs/部署说明.md) |

## 目录结构

```text
设计/       需求、架构、接口和图表源文件
研发/       src源码、web及只读资产
测试/       tests、黄金集、夹具、验收报告与证据
优化/       性能、JMeter、Badcase及评测
部署/       安装启停、依赖与运行配置
data/ logs/ 原位保留持久状态及日志
```

## 快速开始

```bash
# 1) 安装（conda + CUDA 检测）
bash 部署/deploy/install_env.sh
conda activate wo031

# 2) 一键构建（盘点→解析→多模态→抽取→清洗→切块→向量→图谱→评测）
PYTHONPATH=研发/src python 研发/scripts/build_all.py

# 3) 启动接口
bash 部署/deploy/start_all.sh
curl http://127.0.0.1:8031/health

# 4) 测试与压测
PYTHONPATH=研发/src python -m pytest -q
python 优化/scripts/perf_test.py --concurrency 20 --duration 30

# 5) 重新生成验收图表/截图
python 测试/scripts/make_evidence.py
```

## 技术亮点

1. **端到端可追溯**：资产 `doc_id + SHA-256 + Commit`，知识条目带来源文档/章节/页码；
2. **异步解析工程化**：asyncio + 线程池、并发度 4、120s 超时、3 次指数退避，失败落异常台账；
3. **多模态识别**：QF/KM/FR/U1/PLC 元器件、上下游连接、坐标切片、低置信度复核；
4. **14 字段统一 Schema**：缺失置 null、置信度 <0.75 进复核，禁止编造；
5. **三策略 Hit@3 对照**：固定 / 语义锚点 / Parent-Child，同一 105 条测试集；
6. **向量库幂等 + 快照**：`(chunk_id, version)` 去重，NPZ 快照可回滚，导出 Qdrant/Milvus points；
7. **五元组图谱**：设备→部件→故障码→根因→备件，节点/关系全带证据，Cypher MERGE 幂等；
8. **可降级架构**：MySQL/MongoDB/Redis/Neo4j/Qdrant 未部署时使用同语义本地适配器并显式标注。

## 验收结果

完整指标见 [测试/docs/验收报告.md](测试/docs/验收报告.md) 与 [测试/docs/测试报告.md](测试/docs/测试报告.md)，
可视化证据见 `docs/images/`。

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

现有 `测试/docs/images/ui_pytest.png` 等由报告脚本离线渲染为证据卡，**不是浏览器或终端原始截图**；未在本次重新生成。性能图归档 `优化/docs/images/`，架构图归档 `设计/docs/images/`。
