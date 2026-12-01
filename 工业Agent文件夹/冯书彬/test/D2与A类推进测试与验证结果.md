# D2 产品接入 + A 类 T10–T15 推进 · 测试与验证结果（2026-12-01）

> 口径：全部用例在本轮**真实执行**，命令输出与证据 JSON 落盘；
> 未沿用历史结论、未伪造实测、未覆盖既有基线文件（历史不重写）。

## 一、用例清单与结果

| 编号 | 用例 | 方法 | 真实结果 | 判定 |
|---|---|---|---|---|
| D2-01 | 全量语法编译 | `python -m compileall -q coding/` | rc=0，68 个 `.py` 全部通过 | ✅ |
| D2-02 | 调用点兼容 | `grep` 全部 `HybridRetriever(` / `GraphQueryEvaluator(` | 8 处均为单参数，新增参数带默认值，全部兼容 | ✅ |
| D2-03 | 默认路径配置 | `RealBackendConfig({}).describe()` | `enabled_any=false`、口令 `False`、collection 名隔离 | ✅ |
| D2-04 | 默认工厂返回 | `RealBackendFactory.dense()` / `graph_engine()` | 均 `None` | ✅ |
| D2-05 | 默认检索零回归 | 100 条 golden + 产品 `HybridRetriever` | `hit@3=0.9600` == 基线 0.9600，`delta=0.0000`，`dense=DenseIndex` | ✅ |
| D2-06 | 默认图谱零回归 | 273 条 dataset + `GraphQueryEvaluator().run(persist=False)` | `records_equal=True`、`dataset_equal=True`、main 1.0 / neg 1.0 / var 0.8702 | ✅ |
| D2-07 | 历史文件字节守门 | 既有 CLI 落盘前后 `sha256sum` | `p0_graph_query_eval_result.json` `5bd0d725…`、`wo3_ir_result.json` `83c32d55…` **完全一致** | ✅ |
| D2-08 | 真实 Milvus 1024 维握手 | REST v2 create/insert/search/drop | 四步全 `code=0`，Top-3 命中，测试后清理 | ✅ |
| D2-09 | 真实 Milvus 产品注入 | 工厂建库 → `HybridRetriever(dense_backend=...)` → 100 golden | `hit@3=0.9600`、`dense_class=MilvusDenseBackend`、ANN 时延留档 | ✅ |
| D2-10 | 真实 Milvus 隔离 | 建库前 before 快照 → 测后 after 集合比较 | `others_unchanged=True`（4 个 rag_* 集合相等、自建已清除） | ✅ |
| D2-11 | 真实 Neo4j 容器生命周期 | `ensure` → `wait_ready` → 灌 131 条 Cypher → label 校验 `rm -f` | 就绪、灌库成功、`removed=True / label_verified=True` | ✅ |
| D2-12 | 真实 Neo4j strict 轨 | 产品 `GraphQueryEvaluator(engine=...)` 273 次真实参数化 Cypher | main 0.9925 / neg 1.0 / var 0.0076（与 S2 逐字一致） | ✅ |
| D2-13 | 真实 Neo4j norm 轨 | `norm_name` 属性 + `_norm` 注入，273 次真实 Cypher | main 0.9925 / neg 1.0 / var 0.8626（与 S2 逐字一致） | ✅ |
| D2-14 | 单文件 ≤300 行 | 4 个新增/改动源码 `wc -l` | 278 / 205 / 187 / 299 / 197 / 41，全部合规 | ✅ |
| T12-01 | 本地 CI 门禁 | `bash deploy/local_ci_gate.sh` | 编译 68/68、`over_limit=[]`、5 份基线 sha256 不变、零回归、既有门禁 PASS → `PASS` | ✅ |
| T12-02 | 幂等性 | 连跑 2 次 | 均 PASS，日志追加于 `deploy/logs/local_ci_gate.log` | ✅ |
| T12-03 | 平台 CI 如实标注 | `git remote -v` / `.github/workflows` 存在性 | remote 空、无 workflows、`platform_ci_executed_here=False` | ✅（如实） |
| T10–T15 | 逐项真实可实现性判定 | 运行时探测包 / key / GPU / Ollama / OCR / 图纸 / Docker / git | 仅 T12 本地部分闭环；T10/T11/T13/T14/T15 如实标注未闭环，未生成空壳 | ✅（如实） |

## 二、证据文件

| 文件 | 内容 |
|---|---|
| `test/data/t09_d2_product_integration.json` | D2 默认零回归 + 真实 Milvus / Neo4j 双轨 + 容器生命周期 + 隔离边界 |
| `test/data/t12_local_ci_gate.json` | T12 五项检查、平台探测、既有门禁 verdict、诚实边界 |
| `deploy/logs/local_ci_gate.log` | bash 幂等脚本真实运行日志（含 2 次 PASS） |
| `test/data/s1_milvus_retest.json` / `s2_neo4j_retest.json` | S1/S2 基线（只读对照，未改写） |
| 截图 129–134（见 `test/data/d2_a_screenshots.json`） | CDP 真实渲染证据页，逐张复核 |

## 三、测试中的真实修正（如实记录，不掩饰）

1. `others_before=5 / after=4` 首轮出现：before 快照误在建库**之后**取（含自建 collection）。
   已改为建库前取快照，并用**集合比较**消除 Milvus list 返回顺序不稳定，最终
   `others_unchanged=True`。
2. `t09_d2_product_integration.py` 初版 309 行超 ≤300 规范：精简 docstring、
   合并重复导入、去掉未使用符号，压到 **299 行**，逻辑未变、重跑结果一致。
3. `Neo4j.norm` 轨初期有一段冗余 `SET n.norm_name = n.name` 试探写法，
   已清理为直接按 `_norm` 映射批量写，逻辑等价于 S2 的 `set_norm_names()`。
4. `p0_graph_query_eval.py` 注入真实引擎时 `limitations` 原写「无真实 Neo4j」，
   已改为按 `engine_id` 动态标注，避免真实结果被错误标注为代理。
5. 两处产品文件注入后，`run(persist=True)` 默认行为保持不变，经 sha256 证实。
6. **证据页取值错误修正**：截图复核发现"真实 Milvus 灌入"显示 28 —— 实为
   `build_steps[-1]["rows"]` 取了最后一批（228=4×50+28）的行数。已改为
   `MilvusDenseBackend.build()` 保存真实建库结果 `build_result`（`row_count=228`
   为灌入总数），证据 JSON 与截图同步重跑重渲染，其余指标（0.96 / 0.9925 /
   0.8626）不变。发现于截图逐张复核环节，如实记录。

## 四、诚实边界

- D2 本地 PASS **不代表** 线上切换真实库（未重新发布、开关默认全关）；
- 真实库为他人实例 + 一次性容器，无专用实例 / 持久卷；
- DF-01 Cypher tail 截断、DF-02 精确匹配零容错缺陷**未修**（按用户指令留优化阶段）；
- T12 本地门禁 PASS **不等于** 平台 CI 通过；
- 本轮零删除 / 零清空 / 零销毁 / 零历史重写 / 零线上变更 / 零重新发布。
