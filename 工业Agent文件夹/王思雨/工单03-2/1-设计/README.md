# 1-设计

混合检索设计：查询改写与工业黑话映射 → Dense（BGE）+ BM25 双路召回 → RRF 融合 → bge-reranker 精排 → 知识图谱五元组增强 → Top-3 证据。

