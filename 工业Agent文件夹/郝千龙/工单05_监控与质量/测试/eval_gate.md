# 质量门禁报告（自动生成）

- 结论：**PASS**
- 生成时间：2026-11-27T14:19:29

| 指标 | 实测 | 阈值 | 结果 |
| --- | --- | --- | --- |
| retrieval_hit@3 | 0.9919 | 0.9 | ✅ |
| context_recall | 0.9583 | 0.75 | ✅ |
| faithfulness | 1.0 | 0.75 | ✅ |
| answer_relevance | 0.5789 | 0.45 | ✅ |
| fault_code_accuracy | 1.0 | 0.85 | ✅ |
| safety_compliance | 1.0 | 1.0 | ✅ |
| json_valid_rate | 1.0 | 1.0 | ✅ |
| p95_latency_ms | 212.27 | 8000 | ✅ |

> 指标为确定性启发式计算；生产可替换为 Ragas/LLM-as-Judge，字段保持一致。