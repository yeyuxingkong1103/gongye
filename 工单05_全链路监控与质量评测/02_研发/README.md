# 工单05 · 研发模块说明

> 全链路监控 · Badcase治理 · RAG/Agent自动化评测 · 质量门禁 · 数据飞轮
> 运行环境：Python 3.13+，仅依赖标准库（Pillow 仅用于测试截图渲染）。

## 一、模块与类职责

| 文件 | 核心类 | 职责 |
|---|---|---|
| `tracer.py` | `Tracer` | OTel兼容 Trace/Span 生成、节点耗时/状态/异常、5类告警、Token/缓存/成本、多维查询 |
| `badcase_manager.py` | `BadcaseManager` | 四级(P0~P3)×六类缺陷分类、原始证据保留、AI假设标注、Git Issue闭环、复测 |
| `rag_evaluator.py` | `RAGEvaluator` | Context Recall / Faithfulness / Answer Relevance 三指标确定性计算与基线比对 |
| `agent_evaluator.py` | `AgentEvaluator` | 诊断JSON六核心字段校验、任务/工具/结构化成功率、12条安全专项（一票否决） |
| `quality_gate.py` | `QualityGate` | 通过/不通过/安全一票否决三结果、2pt回退阻断、Git CI状态写入 |
| `data_flywheel.py` | `DataFlywheel` | 线上故障复核脱敏入库、版本递增、自动回归评测与指标不回退校验 |
| `eval_gate.py` | -（脚本） | 统一入口七步流程：加载→批量执行→RAG三指标→Agent质量→安全专项→报告→门禁 |
| `generate_golden.py` | `GoldenBuilder` | 复用工单02的100条 + 补充03/04能力20条 = 120条金测集，专家签核33.3% |
| `sample_data.py` | `DemoDataGenerator` | 生成6条Trace、8条Badcase、监控面板、治理报告、4种门禁场景，真实可运行 |

## 二、数据文件

| 文件 | 内容 |
|---|---|
| `golden_test_set.jsonl` | 120条，每条含 `ground_truth`（来源/章节/关键实体/安全要求/备件）、`expert_reviewed`、`commit_sha` |
| `traces.jsonl` | 6条完整 Trace（正常、低置信度、工具失败、安全违规、模型超时、链路中断） |
| `badcases.jsonl` | 8条 Badcase，覆盖四级六类，其中一条完成完整治理闭环 |
| `monitoring_panel.json` | 监控面板聚合数据（告警分布、Token/成本、节点平均耗时） |
| `badcase_governance_report.json` | Badcase治理报告（分布、闭环率、证据完整性、AI假设标记） |
| `gate_results.json` | 4种门禁场景：PASS / FAIL / SECURITY_VETO / 2pt回退阻断 |
| `eval_report.json` | `eval_gate.py` 默认运行产出的完整评测报告 |
| `baseline_low.json` | 用于演示"指标未达标"判定路径的低基线 |

## 三、复现命令

在本目录（`02_研发`）下执行：

```bash
# 1) 生成 Golden Test Set（120条）
python generate_golden.py

# 2) 生成 Trace / Badcase / 监控面板 / 门禁四场景样本
python sample_data.py

# 3) 运行完整评测与质量门禁（七步）
python eval_gate.py --dataset golden_test_set.jsonl --mode full

# 4) 演示门禁三种结果（人工注入缺陷/安全违规）
python eval_gate.py --dataset golden_test_set.jsonl --mode full --inject-defects GOLDEN-TEST-001 --inject-safety-violation
```

## 四、关键实现约束落点

- **Trace结构**：`tracer.py` 的 `start_trace()` / `start_span()`，trace_id 32位hex、span_id 16位hex，含 parent_span_id、status、events、attributes。
- **四级六类**：`badcase_manager.py` 的 `SEVERITIES` / `DEFECT_TYPES` 常量与 `report()` 校验。
- **原始证据与AI假设**：`badcase_manager.py` 的 `evidence` 只读保留，`ai_analysis.is_hypothesis=True`。
- **六字段校验**：`agent_evaluator.py` 的 `REQUIRED_FIELDS` 与 `_check_field()`。
- **门禁三结果**：`quality_gate.py` 的 `decide()`，安全一票否决优先短路。
- **2pt回退阻断**：`quality_gate.py` 的 `MAX_REGRESSION_PT = 2.0` 与 `compare_baseline()`。
- **Git CI状态**：`quality_gate.py` 的 `write_ci_status()`，仅 PASS 允许合并 PR / 发布 Tag。

## 五、数据性质声明

所有评测指标均由**确定性规则裁判**基于 `ground_truth` 真实计算得出，可重复执行验证；
`_mock_retrieve()` / `_mock_diagnosis()` 是桩实现，**不是真实 LLM/Ragas 生产调用**。
报告中均带 `data_source: "offline_annotated_demo"` 与 `deterministic: true` 标记，
禁止将结果解释为生产环境实测指标或性能承诺。人工注入的缺陷场景显式标注 `injected`。
