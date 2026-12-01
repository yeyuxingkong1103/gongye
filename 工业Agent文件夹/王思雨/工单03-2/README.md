# 工单03-2：工业混合检索与知识图谱增强引擎研发

| 子目录 | 交付内容 | 对应工单要求 |
|---|---|---|
| 1-设计 | README.md | Dense+BM25+RRF+Reranker+图谱设计 |
| 2-研发 | retrieval/ 全部源码、hybrid.yaml、black_slang_map.yaml | 混合检索、黑话映射、RRF、重排 |
| 3-测试 | eval_retrieval.py、retrieval_summary.json、per_query_hybrid.jsonl | Hit@3=94.02%、MRR@3=0.9017 |
| 4-优化 | backfill_mrr.py | 指标回填与调优 |
| 5-部署 | preload_bge.py、download_reranker.py | 模型预加载与离线下载 |

## 补充交付（按用户要求）
- 2-研发/frontend/：本工单独立前端页面（PC/PAD/手机自适应）
- 5-部署/：一键启动环境.bat、一键启动前后端.bat、一键关闭前后端.bat
- 3-测试/截图/：本工单测试截图（PC 端 + 手机端，已命名）

