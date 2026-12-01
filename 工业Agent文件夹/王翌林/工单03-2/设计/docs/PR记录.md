# PR 记录（工单03-2）

> 离线实训环境以 feature 分支 + `--no-ff` 合并记录留痕；每个 PR 含变更范围与验证命令。

| PR | 分支 | 变更范围 | 验证 | 状态 |
|---|---|---|---|---|
| PR-01 | feature/03-2-baseline | Dense-only 基线复测与结果入库 | `run_eval.py --config baseline` | MERGED |
| PR-02 | feature/03-2-hybrid | 黑话改写、BM25、RRF、Reranker 与服务编排 | `pytest tests/test_hybrid.py tests/test_reranker.py` | MERGED |
| PR-03 | feature/03-2-graphrag | 五元组图谱增强与融合 | `pytest tests/test_graph.py`、`/api/v1/graph/fault/ERR04` | MERGED |
| PR-04 | feature/03-2-eval | 评测器、Badcase 对照、压测脚本 | `run_eval.py`、`badcase.py`、`perf_test.py` | MERGED |
| PR-05 | feature/03-2-api | FastAPI 统一检索/诊断接口 | `pytest tests/test_api.py` | MERGED |
| PR-06 | feature/03-2-tests | 11 个测试模块 | `pytest -q` | MERGED |
| PR-07 | feature/03-2-deploy | conda/CUDA 安装、启停脚本、JMeter | 脚本语法检查 + 压测 | MERGED |
| PR-08 | feature/03-2-docs | 设计/接口/报告/截图与 Tag | 文档评审 | MERGED |


## 分支状态

```text
develop
  feature/03-2-api
  feature/03-2-baseline
  feature/03-2-core
  feature/03-2-deploy
  feature/03-2-docs
  feature/03-2-eval
  feature/03-2-evidence
  feature/03-2-graphrag
  feature/03-2-hybrid
  feature/03-2-tests
* main
```

## 提交历史

```text
*   c5e1d05 release: 刷新 PR 记录
|\  
| * fda9958 docs: 刷新 PR 记录与分支/提交证据
* | 0b62ceb release: 刷新发布证据截图
|\| 
| *   d9b5ac4 merge: PR-Evidence 发布证据刷新
| |\  
| | * 1499745 docs(evidence): 刷新 Git 分支图、时延图与接口/pytest 截图至发布提交
| |/  
|/|   
* | 1f4cb39 release: 工单03-2 v1.0（Hit@3 92.38%，Token 成本下降达标）
|\| 
| *   03c8f87 merge: PR-Docs 文档与证据
| |\  
| | * 0c5f20a docs: 设计/接口/测试/验收/优化分析报告、Badcase 对照与证据截图
| |/  
| *   9c338ac merge: PR-Deploy 部署与压测
| |\  
| | * 8a6cff4 feat(deploy): conda/CUDA 安装与启停脚本、JMeter 压测方案
| |/  
| *   dafffa5 merge: PR-Tests 自动化测试
| |\  
| | * f6c5f21 test: 11 个 pytest 模块覆盖改写/召回/精排降级/图谱/缓存/服务/接口
| |/  
| *   235c745 merge: PR-API HTTP 接口
| |\  
| | * 5f2c8f3 feat(api): FastAPI 统一检索/诊断/图谱/指标接口（8个端点）
| |/  
| *   163251f merge: PR-Eval 评测与 Badcase
| |\  
| | * 4e59e9f feat(eval): Hit@3/Recall@3/MRR 评测、Badcase 对照（33条）、缓存成本实验与压测脚本
| |/  
| *   4cd7cfc merge: PR-GraphRAG 图谱增强
| |\  
| | * dd14d75 feat(graphrag): 故障五元组图谱增强与可追溯路径，Hit@3 92.38%
| |/  
| *   381c16f merge: PR-Core 公共层与配置修正
| |\  
| | * 92bf1c7 fix(core): 缓存 TTL 语义、配置版本与双路计时修正；入库构建索引与注入记录
| |/  
| *   882e4c1 merge: PR-Hybrid 混合检索（97/105）
| |\  
| | * 2cc083d feat(hybrid): 黑话改写+双路召回+RRF+精排+文档路由，Hit@3 92.38%
| |/  
| * eece27b merge: PR-Baseline Dense-only 基线复测
|/| 
| * b3571a9 feat(baseline): 复现工单02 Dense-only Top-3 基线（80/105=76.19%）
|/  
* aa1c78d chore: 初始化仓库，导入03-1知识Chunk/向量/图谱与三套检索配置
```
