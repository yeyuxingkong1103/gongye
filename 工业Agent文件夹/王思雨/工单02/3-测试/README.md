# 3-测试

golden_test_set.jsonl：117 条黄金测试集（短码 47 / 多参数 36 / 高危 34）。
badcases_baseline.jsonl：基线 Badcase 抓包（≥20 条，覆盖语义漂移、分块破碎、数据孤岛）。
per_query_baseline.jsonl：逐条检索结果。
badcases_pool.jsonl：打标池。实测基线 Hit@3 = 77.78%，落在 78%±2% 目标区间。

