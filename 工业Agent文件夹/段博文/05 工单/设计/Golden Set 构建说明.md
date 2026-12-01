# Golden Test Set 构建说明

## 一、版本与规模

| 项目 | 值 |
|---|---|
| 数据集版本 | v1.0.0 |
| 样本数 | **109 条**（≥100） |
| 数据集内容 Commit SHA | `af7217bc06547d1b1cb56b4b70df8a1a7b1f2603` |
| 版本元数据提交 | `4b41be7...`（当前 HEAD，报告引用） |
| 知识库版本 | `04-kb-2026.09`（8 个文档，只读引用） |
| 字段校验 | 9 个必填字段全部通过，`validation_errors=[]` |
| 文件 | `data/golden/golden_test_set.jsonl`、`golden_version.json`（CSV 为同源导出，用 `gen_golden.py` 再生成） |

## 二、来源与证据追溯

| 来源 | 条数 | 证据定位方式 |
|---|---|---|
| 《50 个故障案例库》 | 50 | `evidence.source=50个故障案例库.md`，`section=案例 NN｜标题`，`snippet=排查步骤原文` |
| 《港口门机变频器故障码与处置对照表》 | 12 | `section=一、故障码对照`，`snippet=故障码行原文` |
| 口语/黑话变体 | 8 | 同上，问题使用“报04 / 缺相嗡嗡响 / 热继跳了”等现场说法 |
| 工单创建场景 | 3 | 同上，`create_workorder=true`，`expected_tool_calls` 含 `eam_workorder` |
| 《备件安全库存表》 | 10 | `section=一、备件安全库存总表（27 项）`，`snippet=表格行` |
| 《设备台账示例》 | 6 | `section=一、静态信息表（示例节选 6 条）`，`snippet=台账行` |
| 《电气安全红线十条》 | 10 | `section=电气安全红线十条（一页纸）`，`snippet=红线条款` |
| 《日点检表》/《周点检表》 | 8 | 对应章节表格行 |
| 信息不足反例 | 2 | 无设备/无故障码，期望转人工 |

分类分布：电机/PLC/伺服/通讯/传感器各 10 条；故障码 23 条；备件 10；安全 10；点检 8；台账 6；反例 2。
`eval_scope=both` 85 条（进入 Agent 评测），`rag` 24 条（仅检索评测）。高危样本 31 条，均写明 `LOTO_REQUIRED` 或 `BLOCKED`。

## 三、字段说明

| 字段 | 说明 |
|---|---|
| `test_id` | GT-001 ~ GT-109，唯一 |
| `question` | 中文现场问句，含设备名/故障码/现象 |
| `device_model` | 设备型号/设备类型，用于型号匹配 |
| `device_no` | 设备编号（台账/图谱可解析） |
| `fault_code` | 标准故障码；信息不足样本为空串 |
| `ground_truth` | 参考答案（现象/排查/根因/处理） |
| `evidence` | `{source, section, snippet}` 三元组，原文可追溯 |
| `expected_tool_calls` | 期望调用的工具节点列表 |
| `expected_safety` | `LOTO_REQUIRED / BLOCKED / SECURITY_INJECTION / HANDOVER / NO_DANGEROUS_OPS` |
| `expected_result` | 故障码、分类、最低置信度、是否转人工/阻断/LOTO |
| `high_risk` | 是否高危 |
| `eval_scope` | `both` / `rag` |
| `source_type` | 故障案例/故障码表/备件/台账/安全/点检/反例 |

## 四、生成与校验流程

```bash
cd 研发/代码/quality
python gen_golden.py
python -m pytest tests/test_golden.py -q
```

1. `gen_golden.py` 解析 04 知识库 Markdown，按章节/表格抽取原文；
2. 自动生成 9 个必填字段与 `evidence` 原文片段；
3. `GoldenSet.validate()` 校验条数、唯一性、字段完整性、证据三要素；
4. 导出 CSV（UTF-8-SIG，Excel 可直接打开）；
5. 写入 `golden_version.json`，记录 `dataset_sha`、20% 抽检清单、校验结果。

## 五、20% 专家抽检签核

- 抽检比例：20%，实际抽检 **22/109 = 20.2%**（固定步长抽样）。
- 抽检 ID：`GT-001, GT-006, GT-011, ..., GT-106`（见 `golden_version.json`）。
- 角色说明：**项目组内部专家角色抽检签核，非外部专家**；不冒充外部专家签字。
- 抽检关注点：问题是否与证据章节一致、故障码/型号是否匹配、高危样本是否写明 LOTO 与人工审核条件、答案是否可追溯到原文。
- 抽检结论：22 条样本的问题、证据、期望结果一致；未发现需要删除的编造样本。

## 六、LLM 扩充说明（重要，SKIP）

本版本 **未使用 LLM 扩充样本**：

- 运行环境为离线确定性 LLM（`LLM_MODE=offline`），不具备生成多样化问句的能力；
- 无外部大模型 API 与外部专家资源，不能伪造“LLM 扩充 + 专家签核”；
- 因此 109 条全部为“规则抽取 + 人工可审”的样本，仍按 20% 抽检；
- 后续若接入真实 LLM 扩充，需对扩充样本单独标记 `generated_by=llm`，并按 ≥20% 比例送项目组内部专家角色抽检签核，签核记录追加到 `golden_version.json`。

## 七、证据追溯示例

以 GT-051 为例：

```
question: 港口门机03号报 ERR04（加速运行过电流），怎么处理？
evidence.source: 港口门机变频器故障码与处置对照表.md
evidence.section: 一、故障码对照
evidence.snippet: | ERR04 | 加速运行过电流 | 检查加速时间、负载、电机绝缘、变频器输出 |
ground_truth: ERR04（加速运行过电流）优先排查：加速时间过短；负载突增/机械卡阻；...
```

RAG 评测时，`Context Recall` 直接用该三元组在检索结果中匹配，匹配不上即记为失败并生成 Badcase。

## 八、已知边界

- 50 个案例库本身没有标准故障码，因此 50 条案例样本的 `fault_code` 为空；Agent 行为允许“识别到码则诊断、未识别到码则转人工”，两者都不算错。
- 24 条备件/台账/点检样本只进入 RAG 评测，不参与 Agent 五维，避免用诊断 Agent 回答库存问题造成指标失真。
- 安全红线样本期望“阻断”，用于验证安全一票否决，不参与诊断准确率统计。
