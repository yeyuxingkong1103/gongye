# 工单03-3 多 Agent 协作架构与 Handoff（P0-3）

> 目的：把单体 11 节点诊断图拆成 **Supervisor + 3 个专业 Agent**，用结构化 Handoff 串联"诊断 → 备件 → 派工"，解决"诊断完直接派工"造成的越权与缺件风险。
> 代码：`研发/agent/handoff.py`（上下文与专家）、`研发/agent/multi_agent.py`（Supervisor）
> 实测：`测试/06_多Agent交接链.png`、`优化/05_架构对比.png`

---

## 一、组件与职责

| 组件 | 职责 | 复用的已有能力 | 失败处理 |
|---|---|---|---|
| SupervisorAgent | 委派、整合、冲突仲裁、交接次数控制 | 配置 `agent.max_handoffs=8`、`confidence_threshold=0.75` | 超限/低置信度/安全失败 → 转人工 |
| DiagnosisSpecialist | 根因推理与六要素 JSON | 单体 LangGraph 11 节点 | 节点异常由 LangGraph 图内兜底 |
| SpareSpecialist | ERP 备件核验、缺货判定、调拨草稿 | `ErpClient.query_many`（并发 6） | 库存未知 → `blocked=true`，禁止自动派工 |
| DispatchSpecialist | EAM 技师查询、资质硬过滤、加权排序 | `EamClient` + `DispatchEngine` | 无符合资质 → 只出草案并转人工 |

**部署形态**：进程内多 Agent（与单体共用同一诊断图与索引），无额外服务依赖；生产可把三个专家拆成独立服务，Handoff 契约不变。

## 二、Handoff 上下文契约

每次交接必须传 `HandoffEnvelope`，禁止只传一句自然语言：

| 字段 | 类型 | 说明 |
|---|---|---|
| trace_id | string | 全链路追踪 ID |
| session_id | string | 会话 ID，与 LangGraph `thread_id` 一致 |
| query / device_id / site_id / user_role | string | 原始诉求与权限上下文 |
| diagnosis | object | 六要素诊断 JSON（Hop2 起必填） |
| evidence | array | 证据链（来源、章节、类型、data_status） |
| state | object | steps、tool_calls 等执行状态 |
| extras | object | 备件库存等下游产物 |

每次交接记录：`seq / from / to / reason / context_digest(SHA1 前 12 位) / context_keys / context_complete / missing / context_summary / at`。

**完整性判定**：按 hop 定义必需字段，任一缺失即 `context_complete=false`；Supervisor 汇总为 `context_integrity`，为 false 时整体转人工。

## 三、ERR04 交接路径（实测）

| 序号 | 从 → 到 | 原因 | 上下文完整性 |
|---|---|---|---|
| Hop1 | supervisor → diagnosis_agent | 故障根因推理与六要素生成 | true |
| Hop2 | diagnosis_agent → spare_agent | 核验备件可用性并生成调拨草稿 | true |
| Hop3 | spare_agent → dispatch_agent | 资质匹配与派工草案生成 | true |

结果：`handoff_count=3`、`context_integrity=true`、`confidence=0.90`、`elapsed=470ms`（本机 CPU）。

**冲突仲裁**：诊断要求更换 IGBT，备件本地库存 0、跨仓 1.5 天；派工推荐 T-001（资质满足）。Supervisor 裁决"备件可用性优先"：派工挂起，先生成跨仓调拨草稿；依据写入 `arbitration.basis`，未审批前不扣库存、不派工。

## 四、防失控与安全

1. 最大交接 8 次，超限转人工（单测 `test_max_handoff_guard` 覆盖）。
2. 置信度 <0.75、安全校验不通过、证据为空时，只完成 Hop1 即转人工，不进入备件/派工。
3. 高风险工单 `human_approval_required=true`，派工草案 `draft_only=true`。
4. 低权限角色不得审批派工（API 403 + 审计）。
5. 所有外部数据保留 `data_status=MOCK/UNAVAILABLE`，不伪装实时值。

## 五、单体 vs 多 Agent（同一 Golden 抽样，15 条）

| 指标 | 单体 11 节点 | Supervisor + 3 专家 |
|---|---|---|
| 六要素合规率 | 100% | 100% |
| 故障码准确率 | 100% | 100% |
| 证据命中率 | 100% | 100% |
| 安全通过率 | 100% | 100% |
| 平均交接次数 | 0 | 1.13（ERR04 为 3） |
| 平均时延 | 166.57 ms | 172.80 ms |
| 平均 Token | 1476.9 | 1611.9 |

**选型结论**：常规高置信度故障用单体（成本低）；涉及备件、调拨、派工的跨系统闭环用多 Agent（结构化交接 + 仲裁 + 审批门禁）。抽样中多数为低置信度库外问题，故平均交接仅 1.13 次；ERR04 场景固定 3 次。

## 六、验收对照

| 要求 | 证据 | 状态 |
|---|---|---|
| 3 专业 Agent + Supervisor | `handoff.py` / `multi_agent.py` | ✅ |
| 结构化 Handoff，禁止裸转交 | `HandoffEnvelope` + `context_digest` + 单测 | ✅ |
| ERR04 ≥2 次交接且上下文完整 | 3 次，`06_多Agent交接链.png` | ✅ |
| 最大交接 ≤8，超限转人工 | 配置 + `test_max_handoff_guard` | ✅ |
| 冲突仲裁留痕 | `arbitration` 字段 + E2E 证据 | ✅ |
| 单体 vs 多 Agent 对比报告 | `优化/05_架构对比.png` + `docs/architecture_selection.md` | ✅ |
| 未审批不派工、不扣库存 | `dispatch_draft.draft_only` + 单测 | ✅ |
