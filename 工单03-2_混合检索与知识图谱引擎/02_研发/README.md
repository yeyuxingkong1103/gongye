# 02_研发 模块说明

## 1. 概述

本目录实现工单03-2「工业混合检索与知识图谱增强引擎」的全部研发代码。
设计目标：在工单02 Dense-only 基线（Hit@3 78%）之上，通过黑话改写 + Dense/BM25 双路召回 + RRF 融合 + Reranker 精排 + GraphRAG 图谱增强，把 Top-3 准确率提升到 ≥91.7%，同时降低单次 Token 成本 ≥15%。

> **重要声明**：本演示在无 Milvus / Redis / BGE Reranker / Neo4j / LLM 的环境下可完整运行。
> `mock_stores.py` 中的类均为**教学演示替身**（确定性、可复现），不伪装真实外部服务。
> 生产环境应替换为真实客户端；金测集为本地教学演示数据集，指标为本机真实计算。

## 2. 文件与类职责

| 文件 | 核心类 | 职责 |
|---|---|---|
| `demo_data.py` | `KnowledgeBase` / `Chunk` | 32 条故障案例知识块 + 21 条图谱三元组 |
| `mock_stores.py` | `MockRedis` / `DeterministicEmbedding` / `MockReranker` / `MockNeo4j` | Redis(TTL)、向量、Reranker、Neo4j 的可复现替身 |
| `slang_rewriter.py` | `SlangRewriter` | 黑话映射、实体抽取、候选解释、注入剥离、asyncio 并发改写、缓存与 Token 统计 |
| `hybrid_retriever.py` | `HybridRetriever` | Dense Top-20 + BM25 Top-20（代码/元器件/备件加权）+ `asyncio.gather` + RRF 融合 + p50/p95 |
| `reranker_service.py` | `RerankerService` | Top-3 精排、故障码精确匹配保护、Timeout 3s / Retry≤2 / 失败降级 `reranker_status=fallback` |
| `graph_rag_engine.py` | `GraphRAGEngine` | 实体识别→Neo4j 查询→根因/措施/备件/安全制度→证据路径融合 |
| `enhanced_rag_service.py` | `EnhancedRAGService` / `MongoTraceStore` | 统一检索 API（兼容工单02前端）+ 检索明细入库 |
| `rag_evaluator.py` | `RAGEvaluator` | Hit@3 / Recall@3 / MRR、20+ Badcase 复测、有/无缓存成本对比 |
| `generate_demo_data.py` | — | 生成 120 条金测集 + 24 条 Badcase |
| `run_eval.py` | — | 评测入口，生成 `eval_report.json` |
| `demo_run.py` | — | 5 个端到端演示场景（含 ERR04 防盖过、降级、加速比） |

## 3. 运行方式

```bash
cd 02_研发
python generate_demo_data.py   # 生成演示数据（已生成可跳过）
python run_eval.py             # 评测 → eval_report.json
python demo_run.py             # 端到端演示 → demo_output.txt
python -m unittest discover -s ../03_测试 -v   # 单元测试
```

## 4. 已实测指标（2026-11-27，本机）

| 指标 | 基线 | 实测 | 硬指标 | 结论 |
|---|---|---|---|---|
| Hit@3 | 78%（工单02引用） | **93.33%** | ≥91.7% | PASS |
| Recall@3 | — | 93.33% | — | — |
| MRR | — | 0.9153 | — | — |
| 单次 Token 成本降幅 | 无缓存 25380 tok | **71.63%**（热缓存 7200 tok） | ≥15% | PASS |
| 双路 p50 / p95 | — | 0.94ms / 1.32ms | 并发优于串行 | PASS |
| 并发改写加速比 | 串行 1.55s | **14.17×**（100条） | >1 | PASS |
| Badcase 修复 | 24 条 | 24/24 | 逐条复测 | PASS |
| ERR04 防盖过 | ERR02 误召回 | Top-1=C-ERR04 | 不被 ERR02 盖过 | PASS |
| Reranker 降级 | 链路中断 | `fallback`，3 次尝试后降级 | 不中断 | PASS |

## 5. 数据文件

- `slang_dict.json`：黑话映射字典（含 4 条工单原文示例 + 6 条扩展 + 注入模式）。
- `golden_test_set.jsonl`：120 条金测集（32 类故障 × 3 表述 + 5 条复合表述）。
- `badcases.jsonl`：24 条 Badcase（含修复前 Top-1 与人工核定期望 chunk）。
- `eval_report.json`：本机真实评测报告（含 Commit SHA 与配置版本）。
- `retrieval_trace.jsonl`：检索明细（字段对齐 MongoDB 集合，供工单05 Trace 关联）。
- `logs/reranker.log`：Reranker 全过程日志（INFO 落文件，控制台仅 WARNING+）。
