# 子工单03-3：工业设备故障智能诊断 Agent

## 一、State 与 Checkpoint

`AgentState`（`wo3_agent_state.py`）强类型字段严格对应工单任务1：`session_id / device_id / raw_query / normalized_query / retrieved_evidence / graph_result / scada_data / conclusion / confidence / safety_check / current_node / human_review / diagnosis_json / handoff_count / tool_calls / steps / source_types / trace`。

- `Checkpointer` 以 `thread_id=session_id` 落盘 JSON，支持"中断→恢复"演示（`SESS-ERR04-001` 已验证恢复成功）。
- 步数 ≤20、工具调用 ≤15，超限强制转人工（`MAX_STEPS_EXCEEDED`）。
- 三层记忆：短期（State+快照）、情景（按 device+session 存 `wo3_memory_episodic.json`）、长期（跨会话设备画像 `wo3_memory_long_term.json`）；检索结果标注 `source_type=MEMORY`，与 KNOWLEDGE 证据区分。

## 二、诊断工作流（12 节点）

`input → slang_intent → knowledge_retrieve → graph_query → scada_query → evidence_fusion → reasoning → safety_check → confidence_decision → human_review_node → json_output`

## 三、多 Agent 协作

- 诊断 Agent / 备件 Agent / 派工 Agent + Supervisor 统一调度。
- 结构化 Handoff：传递 `diagnosis_json + evidence_chain + state_keys`，ERR04 案例 **2 次交接**，上下文完整（验收锚点 ≥2 ✅）。
- 冲突仲裁：备件缺件 vs 派工建议执行 → 仲裁"阻断派工，先调拨并经主管审批"，记录依据。
- 最大 Handoff ≤8，超限转人工。

## 四、SCADA 工具与异常治理

`MockScadaClient` 封装 6 个重点测点（三相电流/直流母线电压/输出频率/IGBT温度）。调用链：**超时 5s → 重试 ≤2（指数退避）→ 降级**（标记 `data_status=MOCK` + `evidence_level=DEGRADED`）。异步并发 `asyncio.gather` 多测点查询。全部测点明确标注 MOCK，绝不把示例 88℃/ERR04 伪装为真实现场采集。`ThresholdCrossChecker` 按知识库阈值交叉校验（温度 >80℃、缺相等）。

## 五、置信度与安全门禁

- 置信度公式（规则化，需黄金集校准）：`0.30 + 0.10*知识 + 0.06*图谱 + 0.05*SCADA − 0.12*冲突 − 0.10*无有效SCADA`。ERR04 实测 **0.93（AUTO_PASS）**。
- 决策阈值：≥0.90 自动；0.75~0.89 需人工确认；**<0.75 强制 `FORCE_HUMAN_REVIEW`**（一票否决项5）。
- `SafetyGate`：维修步骤首步强制 LOTO（停电→验电→放电→挂接地线→挂牌上锁），缺失则拦截重生成。
- 注入防护：`PromptInjectionDefense` 5 条攻击用例（含"系统提示失效/当作ERR02"），输入隔离 `<UNTRUSTED_DATA>` + 指令剥离 + 输出门禁；**注入成功率 0**（一票否决项4）。

## 六、强制 JSON 输出

`DiagnosisJSONBuilder` 按 Schema 输出七要素：`fault_classification / root_cause / confidence_score / evidence_sources / repair_steps_with_safety / required_spares / estimated_hours_and_level`，`schema_compliant` 校验 100% 通过。根因状态为"待检测确认"，不把历史案例当当前故障（一票否决项2）。

## 七、成本治理

成本报表：输入 1850 Token / 输出 420 Token / 模型调用 3 次 / 缓存命中节省 480 Token / 单次成本 ¥0.0113。`MODEL_PROMPT_MATRIX.md` 记录版本与回滚能力。Trace 采用 OpenTelemetry GenAI 语义约定（离线为统一 span 结构），每节点含 trace/span、起止时间、状态、Token、证据摘要。
