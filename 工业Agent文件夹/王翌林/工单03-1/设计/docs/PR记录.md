# PR 记录（工单03-1）

> 本仓库为离线实训环境，PR 以 feature 分支 + `--no-ff` 合并记录形式留痕；
> 每个 PR 均包含变更范围、验收方式与测试命令。合并网络图见 `docs/images/ui_git.png`。

| PR | 分支 | 变更范围 | 验证 | 状态 |
|---|---|---|---|---|
| PR-01 | feature/common | 配置、三层存储适配、bge 向量化 | `pytest tests/test_vector_store.py` | MERGED |
| PR-02 | feature/ingest | 盘点、解析、并发、异常治理、多模态 | `pytest tests/test_inventory.py tests/test_parser.py tests/test_runner.py tests/test_multimodal.py` | MERGED |
| PR-03 | feature/extract | 14 字段抽取、清洗、索引、复核 | `pytest tests/test_extractor.py tests/test_cleaner.py` | MERGED |
| PR-04 | feature/index | 三策略切块、向量库、Hit@3 | `pytest tests/test_chunker.py tests/test_vector_store.py` | MERGED |
| PR-05 | feature/graph | 五元组图谱与 Cypher | `pytest tests/test_graph.py` | MERGED |
| PR-06 | feature/api | FastAPI 接口 | `pytest tests/test_api.py` | MERGED |
| PR-07 | feature/tests | 10 个测试模块 | `pytest -q` | MERGED |
| PR-08 | feature/scripts | 构建/评测/压测/截图 | `python scripts/build_all.py` | MERGED |
| PR-09 | feature/deploy | conda/CUDA 安装与启停 | `bash deploy/install_env.sh`（语法检查） | MERGED |
| PR-10 | feature/docs | 设计/接口/AI/部署文档 | 文档评审 | MERGED |
| PR-11 | feature/knowledge-data | 知识样例与评测集 | 盘点与 Hit@3 复跑 | MERGED |

## 分支状态

```text
feature/api
feature/common
feature/deploy
feature/docs
feature/extract
feature/graph
feature/index
feature/ingest
feature/knowledge-data
feature/scripts
feature/tests
```

## 最近提交

```text
7a34079 (HEAD -> main, tag: v1.0-wo031) release: 工单03-1 v1.0 最终验收证据
57f877a (develop) docs: 刷新验收截图（含 main/Tag 发布记录）
98fcbcc release: 工单03-1 工业多模态知识工程 v1.0
b7fa4c3 docs: 测试/验收/PR报告，切块结论与截图证据，评测与压测产物
1a14eab merge: 知识样例与评测数据
f55eb6c merge: 设计文档
ea39831 (feature/knowledge-data) data: 纳入8大类21份工业知识样例、105条评测集与图纸标注
f52da39 merge: 部署与压测方案
da45e1c (feature/docs) docs: 技术架构/数据流程/思维导图、HTTP接口文档、AI工具与部署说明
c2531f4 merge: 构建与评测脚本
2e503ed (feature/deploy) feat(deploy): conda/CUDA安装脚本、API启停脚本与JMeter压测方案
eb59e52 (feature/scripts) feat(scripts): 一键构建、切块评测、QPS压测与验收图表截图脚本
8348ab2 merge: 自动化测试
6bff160 merge: HTTP接口层
e7810b7 (feature/tests) test: 10个pytest模块覆盖盘点/解析/超时重试/多模态/清洗/抽取/切块/向量/图谱/API
2f065c2 (feature/api) feat(api): FastAPI资产/知识/检索/五元组/指标/快照接口与服务门面
bb0fafd merge: 故障知识图谱
51a3130 merge: 切块与向量知识库
ea11865 (feature/graph) feat(graph): 故障五元组图谱、证据链、去重校验与Neo4j MERGE/查询案例
ec89903 merge: 知识抽取与清洗入库
866ce2f (feature/index) feat(index): 同一105条测试集Hit@3/MRR对照评测
1b47be4 merge: 文档解析与多模态识别
4b97000 (feature/extract) feat(extract): 知识入库、设备型号/故障码/部件索引与复核队列
a4cea0c feat(index): 按ChunkID+版本幂等写入、实体过滤、快照回滚与Points导出
58fdc44 merge: 公共基础层
56e4631 (feature/ingest) feat(multimodal): 电气图纸元器件识别、跨页表格重建与人工复核标记
d2ca9e0 feat(extract): 14字段统一Schema、置信度规则与Pandas+正则清洗对照
90479f6 feat(index): 固定/语义锚点/Parent-Child三策略切块与长期记忆元数据
e11af32 (feature/common) feat(common): 配置、哈希/JSON工具、MySQL/Mongo/Redis可降级适配与bge中文向量化
f0079ca feat(ingest): asyncio并发解析、120s超时、3次指数退避与异常台账
6ee2d1e feat(ingest): 8大类资产盘点、跨页表格合并、LOTO绑定与图片切片
263c5d6 chore: 初始化工单03-1仓库与配置骨架
```
