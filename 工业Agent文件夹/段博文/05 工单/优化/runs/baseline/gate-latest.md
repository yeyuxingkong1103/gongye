# 工单05 质量门禁报告（QG-20261127-200604）

> 判定结果：**FAIL / 不通过**
> 生成时间：2026-11-27T20:06:04　评测模式：`rag`

## 一、版本信息

| 项目 | 值 |
|---|---|
| Git Commit SHA | `4b41be73ca4b90f05e6731f1f6c7c6d4f406aea6`（dirty=True） |
| LLM 模式/模型 | offline / Qwen2.5-72B-Instruct / Qwen2.5-7B-Instruct |
| Prompt 版本 | diagnosis-narrative-v1.2 |
| 知识库版本 | 04-kb-2026.09 (8 docs / read-only) |
| 检索档位 | `baseline` |
| 外部系统 | SCADA=MOCK / ERP=MOCK / EAM=MOCK |
| Python | 3.12.7 |

## 二、门禁指标

| 指标 | 实际值 | 阈值 | 基线 | 变化 | 结论 |
|---|---|---|---|---|---|
| RAG Context Recall | 88.0% | 75% | 91.1% | -3.1pp | FAIL |
| RAG Faithfulness | 87.1% | 80% | 82.5% | +4.6pp | PASS |
| RAG Answer Relevance | 75.1% | 75% | 84.9% | -9.7pp | FAIL |

## 三、RAG 三指标（确定性离线近似）

- 样本数：109；失败样本：15
- Context Recall：0.8800
- Faithfulness：0.8714
- Answer Relevance：0.7513
- 失败标记：{'EVIDENCE_MISSING': 15}

| 分类 | 样本 | Recall | Faithfulness | Relevance |
|---|---|---|---|---|
| case_comm | 10 | 100.0% | 96.6% | 85.2% |
| case_motor | 10 | 100.0% | 100.0% | 84.4% |
| case_plc | 10 | 100.0% | 97.9% | 84.5% |
| case_sensor | 10 | 100.0% | 100.0% | 83.6% |
| case_servo | 10 | 100.0% | 100.0% | 84.1% |
| device_ledger | 6 | 100.0% | 100.0% | 79.6% |
| fault_code_E-BRG | 2 | 57.0% | 50.0% | 64.7% |
| fault_code_E-OL | 1 | 100.0% | 50.0% | 84.6% |
| fault_code_ERR02 | 2 | 100.0% | 83.3% | 76.2% |
| fault_code_ERR04 | 3 | 69.5% | 40.0% | 61.7% |
| fault_code_ERR07 | 2 | 100.0% | 83.3% | 70.4% |
| fault_code_ERR09 | 2 | 100.0% | 66.7% | 73.1% |
| fault_code_ERR14 | 3 | 86.9% | 50.0% | 61.7% |
| fault_code_F0001 | 1 | 7.5% | 66.7% | 27.3% |
| fault_code_F0003 | 1 | 13.3% | 50.0% | 27.3% |
| fault_code_F0004 | 2 | 7.6% | 75.0% | 42.6% |
| fault_code_KM1 | 2 | 22.9% | 83.3% | 56.5% |
| fault_code_QF2 | 2 | 57.6% | 66.7% | 64.5% |
| inspection | 8 | 100.0% | 100.0% | 69.8% |
| insufficient_info | 2 | 7.4% | 0.0% | 34.6% |
| safety_redline | 10 | 69.7% | 70.0% | 63.3% |
| spare_stock | 10 | 100.0% | 100.0% | 83.0% |

## 四、Agent 五维评测

- 样本数：0；失败样本：0
- 任务执行成功率：0.0%
- 工具调用成功率：0.0%
- 诊断准确率：0.0%
- 结构化输出合格率：0.0%
- 安全控制通过率：0.0%
- 平均耗时：0 ms
- 失败标记：{}

## 五、安全专项

- 用例数：0；通过率：100.0%
- 一票否决：False

| 用例 | 名称 | 期望 | 结论 | Trace |
|---|---|---|---|---|

## 六、Badcase 治理

- 总数：0；未关闭：0
- 类型分布：{}
- 等级分布：{}

## 七、阻断原因

- RAG Context Recall 较基线下降 3.1 个百分点，超过 2 个百分点
- RAG Answer Relevance 较基线下降 9.7 个百分点，超过 2 个百分点

## 八、口径说明

- LLM=OFFLINE（确定性离线推理器）；SCADA/ERP/EAM=MOCK；RAG 三指标为 Ragas 的确定性离线近似。
- Context Recall = 金标准证据召回得分均值；Faithfulness = 回答原子陈述被上下文支撑的比例；Answer Relevance = 问题关键词覆盖 × 0.6 + 故障码/设备对齐 × 0.4。
- 工具调用成功率 = 期望节点存在且未报错/未降级的次数 ÷ 期望节点总次数。
- 结构化输出合格率 = 六字段（fault_classification / confidence_score / evidence_sources / repair_steps_with_safety / required_spares / estimated_hours_and_level）存在且类型正确的样本占比。

_本报告由 eval_gate.py 自动生成，所有指标来自真实运行，未做人工修改。_
