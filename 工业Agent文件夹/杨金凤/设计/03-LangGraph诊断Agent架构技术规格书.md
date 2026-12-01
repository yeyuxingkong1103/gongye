# 03 LangGraph 诊断 Agent 架构技术规格书（PRD）

> 对应工单01第 11 页："LangGraph 诊断 Agent 架构技术规格图（涵盖多模态输入层、黑话转写层、MinerU 解析与混合检索/图谱层、Scada-LTS /ERP 工具调用层、结构化 JSON 工单输出与数据飞轮层）"。
> 标注约定：**【工单给定】**｜**【真实数据】**（源仓库可查）｜**【设计假设】**（本规格书选型，非实测）。

## 3.1 架构总图

```mermaid
flowchart TD
    subgraph L1["第一层 多模态输入层"]
        I1["语音输入<br/>ASR转写"]
        I2["图片输入<br/>OCR与铭牌识别"]
        I3["文本输入<br/>现场黑话描述"]
        I4["输入归一节点<br/>normalize_input"]
    end

    subgraph L2["第二层 黑话转写层"]
        T1["术语映射节点<br/>slang_normalize"]
        T2["故障码与元器件锚定"]
        T3["规范查询串输出"]
    end

    subgraph L3["第三层 MinerU解析与混合检索图谱层"]
        P1["离线分支 MinerU解析<br/>版面还原 表格抽取 OCR"]
        P2["工业锚点分块<br/>设备 系统 故障码 部件"]
        P3["向量库写入<br/>chunk加元数据"]
        P4["Neo4j五元组写入<br/>设备-现象-原因-部件-方案"]
        P5["Dense加BM25双路召回"]
        P6["RRF重排加rerank精排"]
        P7["图谱推理扩展"]
    end

    subgraph L4["第四层 SCADA与ERP工具调用层"]
        X1["SCADA工具节点<br/>测点快照 活跃告警"]
        X2["ERP工具节点<br/>库存 库位 跨仓调拨"]
    end

    subgraph L5["第五层 结构化输出与数据飞轮层"]
        O1["LOTO合规校验节点<br/>loto_gate"]
        O2["置信度路由节点<br/>confidence_gate"]
        O3["专家审核中断节点<br/>human_review"]
        O4["结构化JSON生成节点<br/>build_workorder_json"]
        O5["EAM派工节点<br/>create_and_dispatch"]
        O6["完工回填与脱敏沉淀节点<br/>flywheel_writeback"]
    end

    I1 --> I4
    I2 --> I4
    I3 --> I4
    I4 --> T1 --> T2 --> T3 --> P5

    P1 --> P2
    P2 --> P3 --> P5
    P2 --> P4 --> P7
    P5 --> P6 --> P7 --> X1 --> O1 --> O2

    O2 -->|"小于0.75 转人工"| O3 --> O4
    O2 -->|"大于等于0.75 自动派工"| O4
    O4 --> X2 --> O5 --> O6
    O6 -->|"脱敏新案例回流"| P3
    O6 -->|"新五元组回流"| P4
```

## 3.2 State 字段定义（AgentState / TypedDict）

> 状态在节点间单向累积、只追加不覆盖关键字段；所有外部工具返回值必须写入 State 才能进入后续节点，保证可追溯。

| 字段 | 类型 | 说明 | 写入节点 | 读取节点 |
|---|---|---|---|---|
| `session_id` | str | 一次提报-诊断-派工的唯一会话号 | normalize_input | 全链路（日志关联） |
| `device_id` | str | 设备编号，如 `EQ-PORT-CRANE-03`【工单给定示例】 | normalize_input / 人工补录 | SCADA、EAM |
| `site_id` | enum | 基地：`华东` / `华南` / `西南`【工单给定】 | normalize_input | ERP |
| `raw_input` | dict | `{audio_url, images[], text}` 原始多模态载荷 | normalize_input | — |
| `modality` | enum | `VOICE` / `IMAGE` / `TEXT` / `MIXED` | normalize_input | 路由分支 |
| `normalized_text` | str | 去噪后的现象描述 | normalize_input | slang_normalize |
| `slang_hits` | list[dict] | 命中的黑话映射：`{colloquial, term, code, case_id}` | slang_normalize | build_workorder_json |
| `domain_terms` | list[str] | 规范术语与故障码集合 | slang_normalize | Dense/BM25 |
| `query_embedding` | list[float] | 规范查询串向量 | P5 前置 | P5 |
| `candidate_chunks` | list[dict] | 双路召回候选，含 `file_name#section/page` | P5 | P6 |
| `kg_facts` | list[dict] | 图谱五元组事实 | P7 | build_workorder_json |
| `reranked_evidence` | list[dict] | RRF+rereank 后证据，含 `match_rate` | P6 | O1/O2/O4 |
| `scada_snapshot` | dict | `{xid, value, timestamp, quality_flag}` 列表 | X1 | O1/O2/O4 |
| `active_alarms` | list[dict] | 活跃告警码，如 `ERR04: Hardware Overcurrent`【工单给定】 | X1 | T1/P7 |
| `erp_spares` | list[dict] | `{part_no, local_stock, safety_stock, is_shortage, bin_location, cross_warehouse}` | X2 | O4 |
| `shortage_flag` | bool | 缺件预警位：`local_stock<=0 and is_shortage==true`【工单给定】 | X2 | O4 |
| `cross_warehouse_drafts` | list[dict] | 跨仓调拨申请草稿 | X2 | O4 |
| `loto_check` | dict | `{passed, missing_steps[], citations[]}`；首条必须为 LOTO 且引用红线条款 | O1 | O2 |
| `confidence_score` | float | 0～1；SCADA 越阈值校验后可拉升至 0.90+【工单给定】 | O2 | O2/O3/O4 |
| `route_decision` | enum | `AUTO_DISPATCH` / `EXPERT_REVIEW` / `RECONSTRUCT` | O2 | O3/O4 |
| `diagnosis_json` | dict | 6 大要素工单 JSON（见 3.5） | O4 | O5 |
| `human_review` | dict | 专家复核意见与签核人 | O3 | O4/O6 |
| `flywheel_payload` | dict | 脱敏后的实际原因/备件/工时/新案例 | O6 | P3/P4 |

## 3.3 节点（Node）规格

| 节点 ID | 名称 | 类型 | 输入 → 输出 | 关键逻辑 | 失败/兜底 |
|---|---|---|---|---|---|
| `normalize_input` | 输入归一 | 功能节点 | raw_input → normalized_text, modality | ASR 转写、OCR 铭牌识别、文本清洗；补录 device_id 与 site_id | 模态识别失败转纯文本分支 |
| `slang_normalize` | 黑话转写 | 检索+LLM | normalized_text → slang_hits, domain_terms | 查映射字典（见文档06）最长匹配优先；未命中词走 LLM 上下文推断并标 `unmapped=true` | 未命中词进入人工复核备注 |
| `retrieve_dense_bm25` | 双路召回 | 检索节点 | domain_terms → candidate_chunks | Dense 与 BM25 并行，各取 Top-K【设计假设：K=20/路】 | 单路失败则用另一路结果 |
| `rrf_rerank` | 融合精排 | 算法节点 | candidate_chunks → reranked_evidence | RRF 融合（设计假设 k=60）+ reranker 精排；保留溯源字段 | 证据不足时降低 confidence_score |
| `kg_reason` | 图谱推理 | 图查询节点 | 术语+证据 → kg_facts | Neo4j 五元组「设备—现象—原因—部件—方案」扩展一跳/二跳 | 图谱无命中则仅用向量证据 |
| `scada_tool` | SCADA 工具 | Tool 节点 | device_id/xid → scada_snapshot, active_alarms | 调 `/api/point_value/getValue/{xid}` 与 `/api/events/search`；过欠压越阈值时输出 `voltage_deviation=true` | 接口超时不得拉高置信度，标注 `scada_unavailable` |
| `loto_gate` | 安全闸 | 校验节点 | repair_steps → loto_check | 首步必须为安全警告且引用《电气安全红线十条.md》条款；停电/验电/放电/接地/挂牌五要素齐备【工单给定】 | `passed=false` → 返回 `RECONSTRUCT` 强制重构 |
| `confidence_gate` | 置信度路由 | 条件节点 | confidence_score → route_decision | `<0.75` → `EXPERT_REVIEW`；`>=0.75` → `AUTO_DISPATCH`【工单给定】 | 无置信度字段时按 0.0 处理转人工 |
| `human_review` | 专家审核 | **中断节点（interrupt）** | diagnosis_json → human_review | LangGraph `interrupt()` 挂起等待专家签核；P0/高压场景强制进入 | 超时未签核保持挂起并告警 |
| `build_workorder_json` | 结构化输出 | 生成节点 | 全部证据 → diagnosis_json | 严格溯源 Prompt 生成 6 大要素 JSON；缺件写入 `spare_shortage_warning` | Schema 校验失败重试一次后转人工 |
| `erp_tool` | ERP 工具 | Tool 节点 | required_spares → erp_spares, shortage_flag | 逐项调 `query_spare_inventory(part_no, site_id)` | 查询失败按"未知"处理，禁止假设有货 |
| `eam_dispatch` | EAM 派工 | Tool 节点 | diagnosis_json → workorder_id | `POST /api/eam/v1/workorder/create_and_dispatch`；技能标签+负荷度匹配 | 无匹配技师时留池待派 |
| `flywheel_writeback` | 数据飞轮 | 写回节点 | 完工回填 → flywheel_payload | 自动脱敏（人名/工单号/具体日期）后写入向量库与图谱；同步点检表/保养周期建议 | 脱敏失败不得入库 |

## 3.4 边（Edge）与条件路由

| 起点 | 终点 | 类型 | 条件/说明 |
|---|---|---|---|
| I1/I2/I3 | normalize_input | 普通边 | 按 modality 汇聚 |
| normalize_input → slang_normalize → retrieve_dense_bm25 | — | 普通边 | 顺序执行 |
| retrieve_dense_bm25 → rrf_rerank → kg_reason → scada_tool | — | 普通边 | 先检索后工具校验 |
| scada_tool → loto_gate | — | 普通边 | 无条件 |
| loto_gate → loto_gate | **条件边** | `passed==false` → `RECONSTRUCT`，回到结构化生成前强制重构（最多 2 次，仍失败转人工） |
| loto_gate → confidence_gate | 条件边 | `passed==true` |
| confidence_gate → human_review | 条件边 | `score < 0.75`【工单给定】 |
| confidence_gate → build_workorder_json | 条件边 | `score >= 0.75`【工单给定】 |
| human_review → build_workorder_json | 普通边 | 专家签核后放行 |
| build_workorder_json → erp_tool → eam_dispatch | 普通边 | 备件核验先于派工 |
| eam_dispatch → flywheel_writeback | 普通边 | 完工回填后触发 |
| flywheel_writeback → P3 / P4 | 普通边 | 数据飞轮回流闭环 |

**StateGraph 组装伪代码【设计假设，示意用】**

```text
g = StateGraph(AgentState)
g.add_node("normalize_input", normalize_input)
g.add_node("slang_normalize", slang_normalize)
g.add_node("retrieve", retrieve_dense_bm25)
g.add_node("rerank", rrf_rerank)
g.add_node("kg", kg_reason)
g.add_node("scada", scada_tool)
g.add_node("loto_gate", loto_gate)
g.add_node("confidence_gate", confidence_gate)
g.add_node("expert", human_review)          # interrupt()
g.add_node("build_json", build_workorder_json)
g.add_node("erp", erp_tool)
g.add_node("dispatch", eam_dispatch)
g.add_node("flywheel", flywheel_writeback)

g.set_entry_point("normalize_input")
g.add_edge("normalize_input", "slang_normalize")
g.add_edge("slang_normalize", "retrieve")
g.add_edge("retrieve", "rerank")
g.add_edge("rerank", "kg")
g.add_edge("kg", "scada")
g.add_edge("scada", "loto_gate")
g.add_conditional_edges("loto_gate", route_loto,
    {"RECONSTRUCT": "build_json", "PASS": "confidence_gate"})
g.add_conditional_edges("confidence_gate", route_confidence,
    {"EXPERT_REVIEW": "expert", "AUTO_DISPATCH": "build_json"})
g.add_edge("expert", "build_json")
g.add_edge("build_json", "erp")
g.add_edge("erp", "dispatch")
g.add_edge("dispatch", "flywheel")
g.add_edge("flywheel", END)
```

> 说明：`RECONSTRUCT` 回到 `build_json` 时由 Prompt 注入"上一轮被安全闸拒绝"的反馈，要求重新生成并置顶 LOTO；两轮仍不合规则 `interrupt()` 转人工。

## 3.5 结构化 JSON 输出契约（6 大要素）

严格承接工单01第 9～10 页给定的 6 大要素字段，完整示例见 `07-外部系统接口契约.md`：

| 要素 | 字段 | 必填约束 |
|---|---|---|
| i 故障分类与定位 | `fault_classification{device_id, fault_type, fault_code, root_cause}` | 必须含 fault_code |
| ii 诊断置信度 | `confidence_score` | `<0.75` 触发人工审核流 |
| iii 知识库溯源 | `evidence_sources[{source, section, match_rate}]` / SCADA 指标 | 必须精确到文件名#案例号或规程页码 |
| iv 排故步骤与安全警告 | `repair_steps_with_safety[{step_order, is_safety_warning, warning_source, action}]` | 第 1 步 `is_safety_warning=true` 且引用红线条款 |
| v 所需备件 | `required_spares[{part_no, part_name, quantity, bin_location, stock_status}]` | 必须经 ERP 核验，缺件标记预警 |
| vi 工时与等级 | `estimated_hours_and_level{estimated_hours, urgency_level, assignee_skill_required}` | P0/P1/P2；技能标签 |

## 3.6 技术选型与理由

| 层次 | 选型 | 依据/理由 | 标注 |
|---|---|---|---|
| 流程编排 | **LangGraph** | 原生支持 State、条件边、`interrupt()` 人工审核与循环重构，适配"安全闸重构 + 低置信度转人工"两个强制分支 | 【工单给定框架】 |
| 文档解析 | **MinerU** | PDF/扫描件版面还原、表格与公式抽取、OCR，适配 12000 份含电气原理图的混合文档 | 【工单给定】 |
| 向量检索 | **bge-m3** 类中文 Embedding | 中文工业术语与长文档检索表现稳定，支持稠密+稀疏双表示 | 【设计假设，待评测】 |
| 关键词检索 | **BM25**（中文分词） | 对故障码 `ERR04`、物料号 `SP-INV-FUSE-01` 等精确字符串召回强，弥补纯向量弱点 | 【设计假设】 |
| 融合重排 | **RRF** + reranker | RRF 不需调权即可融合双路召回；reranker 提升 Top 精度以支撑 91.7% 检索准确率目标 | 【工单给定 RRF；reranker 为设计假设】 |
| 知识图谱 | **Neo4j** 五元组 | 工单明确要求"设备—现象—原因—部件—方案"五元组推理 | 【工单给定】 |
| 向量库 | **Milvus / pgvector** | 支持元数据过滤（基地、设备型、密级）与十万级分片扩展 | 【设计假设】 |
| 实时数据 | **Scada-LTS** REST API | 工单指定开源系统、测点 xid 与告警检索接口契约 | 【工单给定】 |
| 业务系统 | **ERP / EAM** 仿真契约 | 工单给定入参/返回结构与派工 Endpoint | 【工单给定】 |
| 会话与缓存 | **Redis** | 保存 Scada-LTS Session Cookie 生命周期与会话态 | 【设计假设】 |
| ASR / OCR | 通用语音转写 + 图片 OCR | 支持一线语音与铭牌照片提报 | 【设计假设】 |

## 3.7 严格溯源 Prompt 三条强制约束【工单给定】

1. **溯源强制**：每个判断必须给出 `evidence_sources`，精确指向 `50个故障案例库.md#案例12` 或规程页码；SCADA 校验须给出 `metric=value`。
2. **安全强制**：`repair_steps_with_safety[0]` 必须是置顶 LOTO 安全警告；若未置顶，输出直接判"不合格并强制重构"。
3. **置信度强制**：`confidence_score < 0.75` 时禁止生成自动派工指令，必须走专家审核流。

## 3.8 可观测性与验收点

- 每个节点记录 `session_id` + 输入/输出摘要 + 耗时，工具调用记录 HTTP 状态码与响应摘要。
- 验收点：①LOTO 合规率 100%；②低置信度转人工触发率；③证据溯源覆盖率 100%；④SCADA 越阈值时置信度拉升行为符合工单约定；⑤缺件预警与跨仓调拨草稿生成率；⑥飞轮回流入库成功率。
- 数据口径提醒：教学 17 篇文档仅用于链路验证；生产侧 12000 份文档需按同构 Schema 扩容，不在本规格书中假设实测性能。
