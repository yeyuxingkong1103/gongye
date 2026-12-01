# 工单03-2：工业混合检索与知识图谱增强引擎

在工单03-1 的 203 个工业知识切片与故障图谱之上，构建**工业增强 RAG**：
黑话识别与 Query 改写 → Dense/BM25 双路并发召回 → RRF 融合 → BGE Reranker 精排 →
Neo4j 五元组图谱增强 → Top-3 证据链；同一 105 条 Golden Set 与工单02 Dense-only 基线对照。

## 交付物导航

| 交付物 | 位置 |
|---|---|
| 设计说明（组件/架构/流程图/思维导图） | [设计/docs/设计说明.md](设计/docs/设计说明.md) |
| HTTP 接口文档 | [设计/docs/API.md](设计/docs/API.md) |
| 检索优化分析报告（含 Badcase 归因） | [优化/docs/检索优化分析报告.md](优化/docs/检索优化分析报告.md) |
| Badcase 修复对照（20+ 条） | [优化/docs/Badcase修复对照.md](优化/docs/Badcase修复对照.md) |
| 测试用例 / 测试报告 | [测试/docs/测试用例.md](测试/docs/测试用例.md)、[测试/docs/测试报告.md](测试/docs/测试报告.md) |
| 验收报告 | [测试/docs/验收报告.md](测试/docs/验收报告.md) |
| AI 工具使用说明 | [设计/docs/AI工具使用说明.md](设计/docs/AI工具使用说明.md) |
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
bash 部署/deploy/install_env.sh && conda activate wo032
export PYTHONPATH=研发/src

python3 研发/scripts/build_all.py        # 索引 + baseline/hybrid/graphrag 评测 + Badcase
python3 测试/scripts/make_evidence.py    # 图表与截图
python3 测试/scripts/make_reports.py     # 报告

bash 部署/deploy/start_all.sh            # http://127.0.0.1:8032
python3 -m pytest -q
```

## 技术亮点

1. **黑话标准化**：46 条工业黑话最长匹配、短码原样保留、模糊表达候选解释；
2. **双路并发**：Dense Top-20 与 BM25 Top-30 并行，p50/p95 与并行节省比例入 trace；
3. **RRF + 精排**：k=60 融合去重；bge-reranker-v2-m3 8 候选/192 token，3s 超时、重试 2、失败 fallback；
4. **两阶段文档路由**：意图路由（点检/备件/演练/保养/安全）+ 文档内最佳切片补位第 3 槽，解决“文档对、章节错”；
5. **短码保护与同源去重**：故障码切片保底 Top-3，同文档多切片降权；
6. **图谱增强**：故障五元组（根因/措施/备件/安全）按证据词重合加权，路径可追溯；
7. **成本治理**：缓存键含配置版本（变更即失效），有/无缓存 Token 成本对照；
8. **输入安全**：12 类 Prompt Injection 模式剥离并转工单05；
9. **可复现实验**：配置 SHA 版本 + Commit + 逐条明细入库。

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
