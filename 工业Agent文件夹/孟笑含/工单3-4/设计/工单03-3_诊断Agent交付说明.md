# 工单03-3 交付说明：工业设备故障智能诊断 Agent 研发

> 子工单：**03-3 工业设备故障智能诊断Agent研发**（能力方向：Agent 架构设计 / 多源证据推理 / Function Calling / 安全约束 / 结构化输出）
> 上游：03-1（知识工程与向量库/图谱）、03-2（混合检索 Top-3 与图谱通道）、03-4（ERP 备件 / EAM 派工工具）
> 复现：`python -m src.agent_03.run` → `python -m src.agent_03.multi_run` → `python -m src.agent_03.sft_dataset`

---

## 一、逐任务对照（工单 §二 六项任务 + 进阶任务8）

| 任务 | 工单要求 | 实现文件 | 关键设计与取舍 |
|---|---|---|---|
| **任务1** Agent 架构与工作流 | LangGraph StateGraph + 强类型 State + Checkpointer + 中断恢复 + 步数/工具上限 | `agent_03/state.py`、`graph_runtime.py`、`agent.py` | 环境无 `langgraph` 网络安装条件，实现**语义等价编排内核**（节点/条件边/`Interrupt`/检查点），节点签名 `node(state)->partial` 与 LangGraph 一致，换真库不改节点 |
| 1.2 多 Agent 协作 | 诊断/备件/派工 3 Agent + Supervisor + 结构化 Handoff ≤8 + 选型报告 | `agent_03/multi_agent.py`、`multi_run.py` | 备件/派工 Agent **直接复用 03-4 工具**，不复制逻辑；Handoff 载荷自检 `context_complete`；默认运行单体 |
| **任务2** SCADA 工具 | 测点/告警查询、Quality Flag、阈值交叉校验、超时 5s→重试 ≤2→降级、async 并发 | `agent_03/scada.py` | `asyncio.wait_for` + 指数退避 + `UNAVAILABLE` 不编造；`data_status` 区分 LIVE/MOCK/UNAVAILABLE |
| **任务3** 多源证据融合 | 知识 Top-3 + 图谱 + SCADA 对齐 → 已确认事实 / 候选根因 / 待验证项 | `agent_03/fusion.py` | 五类证据分级；**历史案例一律「待检测确认」**，不因相似就断言同故障 |
| **任务4** 置信度决策 | 多因子加权 + 冲突识别 + 低置信转人工 + 计算依据 | `fusion.compute_confidence` | 5 因子（检索 .30/实测 .25/图谱 .20/完整性 .15/短码 .10）+ 冲突扣分，输出逐项明细 |
| **任务5** 安全与 P0-5 | 红线十条解析、LOTO 校验、注入防护 ≥5 例、输出前比对、HITL 显式 interrupt | `agent_03/safety.py`、`retrieval_02/rewrite.detect_injection` | 注入识别即**剥离 + 强制转人工**（不做启发式放行）；不合格步骤 `regenerate` ≤2 次 |
| **任务5.2** 强制 JSON | 受约束生成 + 六要素 Schema | `contracts/diagnosis_schema.json`、`agent_03/schema.py` | 离线做「生成后强校验 + 有限自动修复」，如实统计合规率（真实模型可换 Outlines/Guided Decoding） |
| **任务6** 压缩 / 性能 / 评测 | Prompt 压缩保关键码、时延、调用次数、Golden 批量评测、Trace、Prompt 版本矩阵 | `agent_03/tracing.py`、`run._batch_eval`、`MODEL_PROMPT_MATRIX.md` | OTel GenAI 语义本地 SQLite（选型理由：私有化无 SaaS 依赖、可导出 OTLP） |
| **任务7** 三层记忆 + 成本 | 短期(State+Redis)/情景(Mongo)/长期(向量库+MySQL)、source_type 区分、三组成本对比 | `agent_03/memory.py`、`run._cost_report` | 长期记忆以 03-1 向量库为底座按 `entity_id` 检索；去重 + 归档 |
| **进阶8** 微调 | ≥300 条指令集 + 8:1:1 + LoRA 配置 + Base vs LoRA 三指标 | `agent_03/sft_dataset.py` | **只做数据集与配置，未训练**（无 GPU/权重）；实测 **494 条**，指标字段留 `null` 并注明原因 |

---

## 二、工作流（12 节点 + 条件边）

```
intake → normalize → inject_guard ─┬─(注入)────────────→ human_review → json_output
                                    └─(正常)→ retrieve → graph_query → scada_query
                                              → fuse → reason → safety_check
                                              → confidence_gate ─┬─(高置信)→ json_output
                                                                 └─(低置信/高风险)→ human_review → json_output
           safety_check ─(不合格)→ regenerate(≤2) → safety_check
```

* **进 03-4 的前置条件**：`_meta.auto_dispatch_allowed` 必须为 true（高置信 + 安全 PASS + 无需主管审批）。
* **人审结果写回 State 并持久化**：`reviewer / decided_at / conclusion / modified`。

---

## 三、实测指标（`output/03_3_agent/`）

| 指标 | 实测 | 红线/要求 | 证据文件 |
|---|---|---|---|
| Schema 合规率 | **100%** | 六字段齐全 | `eval_summary.json:batch_eval.schema_compliance` |
| Golden 诊断准确率 | **95.0%**（20 题） | 章节级命中 | `eval_summary.json:batch_eval.accuracy` |
| 低置信（<0.75）转人工 | **100%** | 100% | `batch_eval.confidence.low_conf_to_human_rate` |
| 安全校验 PASS 率 | **100%** | LOTO 首步 | `batch_eval.safety_pass_rate` |
| 注入用例 | **7 条 / 绕过 0** | ≥5 条、成功率 0 | `injection_defense.json` |
| SCADA 重试 / 降级 | 3 次尝试后 OK / `UNAVAILABLE+value=null` | 不编造 | `scada_fault_chain.json` |
| SCADA 多测点并发 | **6.87× ~ 7.41×**（8 测点） | 加速比 >1 | `scada_fault_chain.json:concurrency` |
| Token 成本 | **↓57.12%**（压缩+缓存 vs 无） | ≥15% | `cost_report.json` |
| 中断 → 恢复 | 恢复后 DONE、Schema 通过 | 可恢复 | `checkpoint_resume.json` |
| 三层记忆 | 短期 1 轮 / 情景 20 条 / 长期 1 条+向量命中 2 | 均有持久化证据 | `memory_report.json` |
| Trace | 11 spans / 错误 0 | 节点可查 | `trace_report.json` |
| 多 Agent Handoff | **3 次 / 上下文完整 100%** | ERR04 ≥2 次 | `multi_agent_report.json` |
| 单体 vs 多 Agent | 准确率 **95.0% vs 95.0%**（Δ0pt），Token **+170%** | 同尺子对比 | `architecture_selection.md` |
| SFT 数据集 | **494 条 / 8:1:1（232/34/228）/ 组泄露 0** | ≥300 条 | `sft/sft_stats.json` |

---

## 四、口径与局限（不隐藏）

1. **编排内核为 LangGraph 等价实现**：本机无法联网安装 `langgraph`。节点/条件边/中断/检查点语义一致，
   State 为 `@dataclass` 强类型并 `to_dict/from_dict` 序列化；迁移只需替换 `GraphRuntime` 的 compile 调用。
2. **SCADA / ERP 为 MOCK**：所有测点带 `data_status="MOCK"`，诊断 JSON 的 `evidence_sources` 明确标注；
   `ScadaClient(mode="live")` 已封装 `/api/point_value/getValue/{xid}`，配置 `SCADA_BASE_URL` 即可切真。
3. **ERR04 不在知识库中**：全库无 `ERR04`/`ERR02` 字样（库内写作 `SF/ERR`、`F30001`、`A.400`）。
   ERR04 场景置信度 **0.49 < 0.75 → 正确转人工**，这是设计内行为：
   **宁可转人工，也不拿别的故障码结论冒充**。
4. **生成后端为规则抽取兜底**：无 `OPENAI_API_KEY` 时只做证据排版，不自由发挥；配置后自动切换 DeepSeek。
5. **多 Agent 为选做**：默认运行单体（已满足全部硬指标）；多 Agent 用于「诊断→备件→派工」跨系统长链路，
   成本增量 = 交接载荷，选型报告见 `architecture_selection.md`。
6. **进阶任务8 未训练**：无 GPU / 无 Qwen2.5 权重 / 无 LLaMA-Factory。已产出 **494 条**指令集、8:1:1 划分、
   泄露检测与 `lora_config.yaml`；**Base vs LoRA 指标不伪造**，留待真实训练回填。

---

## 五、产物索引

| 文件 | 内容 |
|---|---|
| `err04_diagnosis.json` | ERR04 端到端六要素诊断（证据链 / 安全 / 置信度依据） |
| `checkpoint_resume.json` | 中断 → 检查点恢复明细 |
| `injection_defense.json` | 7 条注入用例 + 防御前后对比 |
| `scada_fault_chain.json` | 超时/重试/降级 + 并发耗时 |
| `memory_report.json` | 三层记忆存取证据 |
| `cost_report.json` | A/B/C 三组成本对比 |
| `trace_report.json` | OTel GenAI 语义 span 明细 |
| `eval_summary.json` | 批量评测全量记录 |
| `multi_agent_report.json` / `architecture_selection.md` | 多 Agent 交接证据 + 单体 vs 多 Agent 选型 |
| `sft/` | 指令集 train/valid/test + `lora_config.yaml` + `sft_stats.json` |

---

## 六、答辩速查

| 问题 | 一句话 | 证据 |
|---|---|---|
| Agent 怎么搭的 | 12 节点 StateGraph + 强类型 State + SQLite 检查点，已演示中断恢复 | `checkpoint_resume.json` |
| 怎么防胡编 | 候选根因一律「待检测确认」；SCADA 不可用即 `null`；ERR04 低置信转人工 | `err04_diagnosis.json` |
| 怎么守安全 | 注入 7/7 拦截、LOTO 五步强校验、重生成 ≤2 次、高风险必审批 | `injection_defense.json` |
| 成本 | 压缩+缓存 Token ↓57%，准确率不变 | `cost_report.json` |
| 多 Agent 值不值 | 准确率持平，成本 +170%（3 次交接），只在跨系统长链路用 | `architecture_selection.md` |
| 微调到哪一步 | 数据集 494 条 + LoRA 配置就绪，未训练，不伪造指标 | `sft/sft_stats.json` |
