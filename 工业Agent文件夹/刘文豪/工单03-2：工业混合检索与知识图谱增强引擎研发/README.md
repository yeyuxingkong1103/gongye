# 工单5（03-2）：工业混合检索与知识图谱增强引擎研发

在工单02 纯向量基线上，研发工业增强 RAG：黑话改写 → Dense+BM25 双路并发 → RRF → Reranker → GraphRAG → Top-3，并用同一 Golden Set 对比、修复工单02 Badcase。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `jargon_rewriter.py`、`reranker.py`、`hybrid_retriever.py`、`eval_hybrid.py`、`api_hybrid.py` |
| `测试/` | pyunit（8 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始
```bash
python 研发/src/eval_hybrid.py       # 基线 vs 混合 + Badcase + 缓存对比
python 测试/run_tests_and_report.py   # 8 用例 + 截图
python 测试/性能压测/perf_test.py     # QPS/时延/缓存
uvicorn 研发.src.api_hybrid:app --port 8005
```

## 验收（实测，同一 Golden Set 90 条）
| 指标 | Dense 基线 | 混合检索 |
|---|---|---|
| Hit@3 | 55.56% | **100%** |
| Recall@3 | 55.56% | 100% |
| MRR | 0.519 | **0.972** |
| 缺陷 | CODE_DRIFT14/CHUNK8/NO_ACTION18 | **0** |
| Badcase 修复 | — | 40/40 全部修复 |
| 缓存 | 27.9ms/次 | 0.86ms/次（**32x**）|

## 环境
`D:\an\envs\rag`（Python 3.10）。生产态切换 BGE 向量/重排、Milvus、Neo4j、Redis。
