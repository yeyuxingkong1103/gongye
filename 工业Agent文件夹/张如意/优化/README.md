# 优化阶段 · 检索、知识工程、Agent 与质量迭代

本目录汇总从“能跑”到“跑得准、跑得省”的优化证据。

## 目录

### 检索优化/
- `wo03-2_compare.json`：Dense-only 基线 vs 混合检索逐条对比（Hit@3 0.78→0.94）。
- `wo03-2_analysis.json`：Recall@3、MRR、时延、Token 成本、分类指标。
- `配置/`：`hybrid_default.yaml`、`baseline_dense_only.yaml`、`graphrag_experiment.yaml` 三套实验超参。

### 知识工程优化/
- `wo03-1_chunk_compare.json`：固定切块 / 语义锚点 / Parent-Child 三方案 Hit@3 对比（0.72→1.00）。
- `wo03-1_graph_stats.json`：五元组图谱 163 节点 / 161 关系。
- `wo03-1_snapshot_rollback.json`：增量更新前快照、回滚与哈希校验。
- `manifest.json`：17 份文档与解析产物哈希、Commit 绑定。

### Agent与成本/
- `wo03-3_architecture_comparison.json`：单体 vs 多 Agent（任务闭环率 0→0.6，平均 1.6 次 Handoff，Token 开销 +247%）。
- `wo03-3_multi_agent.json`：Supervisor + 诊断/备件/派工，2 次 Handoff，结构化上下文。
- `wo03-3_cost.json`：Token/成本/Prompt 压缩数据。
- `MODEL_PROMPT_MATRIX.md`：Prompt/模型版本矩阵与回滚方法。

### 质量改进/
- `wo05_badcase_report.json`：Badcase 六类型四等级与闭环。
- `wo05_flywheel_report.json`：知识飞轮回归、版本与回滚。
- `wo02_badcase_report.json`：工单02 三类缺陷解剖（27 例）。

## 关键结论

- **召回层**：黑话映射 + 原码保留 + BM25 精确加权 + RRF + Reranker + 图谱增强，解决“ERR04 召成 ERR02 / 召回对但排序错”。
- **切块层**：语义锚点 + 表头跟随 + LOTO 不拆 + Parent-Child，解决“表格/安全框被切碎”。
- **Agent 层**：六要素强制 JSON、LOTO 门禁、低置信转人工、多 Agent 闭环。
- **成本**：有/无缓存 Token 10572→5286（↓50%）；Prompt 压缩保留故障码/单位/安全红线。
- **选型**：纯诊断用单体（低时延、Token 省）；需要备件/派工闭环用多 Agent（+1.6 次 Handoff、+247% Token）。

> 诚实说明：Reranker 为确定性打分模拟；Redis/MongoDB 为本地降级；成本为估算口径。
