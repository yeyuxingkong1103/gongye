# 运行监控面板快照（2026-12-01）

> 数据来源：`研发/data/state/traces.jsonl`（150 条 Trace）、`测试/reports/quality_gate_report.json`、`测试/reports/eval_summary.json`。
> 环境：本地零依赖 MOCK；SCADA/ERP/EAM/LLM 均标注 `data_status=MOCK`。

## 1. 核心指标

| 指标 | 实测值 | 口径 |
|---|---|---|
| Trace 总数 | 150 | traces.jsonl 行数 |
| 端到端耗时 p50 / p95 | 71 ms / 508 ms | Trace.total_ms |
| Token 消耗 p50 / p95 | 1380 / 1591 | Trace.total_tokens |
| 缓存命中 | 8/150（5.3%） | meta.retrieval_detail.cache_hit |
| 质量门禁 | PASS | quality_gate_report.json |
| 注入拦截率 | 100% | 5 条注入用例，绕过 0 条 |
| 混合检索 Hit@3 | 93.2% | 205 条 Golden Set |

## 2. 告警与异常

- 解析异常：0 条（build_stats.json）。
- 安全一票否决：无。
- 工具错误率：0%。
- 低置信度转人工：25/25（100%）。

## 3. 质量与成本

- 知识资产：17 份（含 README），Parent-Child 块 590 个，图谱五元组 277 条。
- Badcase 留痕：15 条；缺陷类型分布 {'CODE_DRIFT': 6, 'CHUNK_BROKEN': 3, 'NO_ACTION': 3, 'SAFETY_VIOLATION': 3}。
- 工单：4 张；状态变更留痕 20 条。

## 4. 口径说明

本快照为**本地 MOCK 环境实测**，不得作为母胎生产环境指标；生产面板须接入 OTel/Langfuse 与真实门禁结果。
