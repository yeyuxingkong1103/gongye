# 工单03-2 · 工业混合检索与知识图谱增强引擎

**能力一句话**：黑话改写 → Dense/BM25 并发召回 → RRF → Reranker（可降级）→ 图谱五元组增强 → 可追溯 Top-3；100 条黄金集 Hit@3 实测 0.78 → 0.94（目标 ≥0.917），MRR 0.683→0.785，Token 10572 → 5286（↓50%）。

**降级清单**（详见 `docs/02-测试结果.md`）：

| 项 | 降级实现 |
|---|---|
| Embedding | hash 字符向量替代 bge-large-zh（无本地模型） |
| 向量库 | 内存索引替代 Milvus/Qdrant |
| Redis | 字典模拟，TTL/配置版本失效已实测，非真实服务 |
| Neo4j | 内存图读 wo03-1 产物，路径与来源保留 |
| Reranker | 确定性打分模拟，超时/重试/fallback 已实测 |
| MongoDB | 评测明细落本地 JSON |
| LLM | 评测不调用，Token 为估算；改写确定性 |
| Git | 本地 Git 历史/分支/Tag 由总交付统一建立（见根目录过程证据） |

## 目录

```
api.py                    META + router + chat_turn
src/slang.py              黑话改写、注入剥离、MockRedis、并发批处理
src/hybrid.py             双路召回、RRF、Reranker、图谱融合、统一检索
src/graph.py              wo03-1 产物五元组推理与关系路径
src/eval.py               评测、成本对比、Badcase 复测、分析报告
tests/test_wo03-2_retrieval.py   15 个真实断言测试
docs/01-设计与实现.md       8 章设计
docs/02-测试结果.md         真实 pytest 输出 + 诚实清单
data/artifacts/            compare / analysis / badcase / injection 产物
```

## 快速验证

```bash
cd "D:/实训一/工单/人工智能NLP-工业设备故障智能诊断与工单管理Agent/人工智能NLP-工业设备故障智能诊断与工单管理Agent/delivery"
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" -m pytest wo03-2/tests -q --basetemp=pytest_tmp/wo03-2
```

## 接口

`/api/wo03-2/meta` · `/slang` · `/retrieve` · `/rerank` · `/graph` · `/eval` · `/analysis`

平台通过 `api.py` 的 `META` 与 `router` 自动挂载；`chat_turn(query, session_id)` 返回 answer/trace/data，安全类问题答案首步强制 LOTO。

## 2026-12-01 补强

- **检索超参配置化**：`configs/retrieval/{hybrid_default,baseline_dense_only,graphrag_experiment}.yaml`；
  `src/config_loader.py` 读取，配置版本自动进入 Redis 缓存键（变更即失效）。
- **指标口径更新**：wo02 黄金集修正 30 条高危题误标后，Dense 基线 0.66→0.78，增强方案 0.97→0.94
  （仍 ≥0.917 目标）；Token 成本↓50% 不变。
- **测试**：15 → 17 passed（新增配置文件解析与版本失效断言）。
