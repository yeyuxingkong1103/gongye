# 《系统业务流程图与 Agent 架构技术规格书（PRD）》

> 工单01 交付物 4 / 4 ｜ 项目：基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统（母胎产品：chenqy.net 案例）
> 客户：某重工智能科技有限公司（华东/华南/西南三大基地，在管设备 3.2 万台+，一线技术员 1,400+ 人，历史文档 12,000+ 份）
> 版本：V1.0 ｜ 适用阶段：工单01 产业认知（为工单02 起的工程实施提供唯一契约来源）

---

## 0. 阅读指引与设计基线

| 章节 | 内容 | 对抗的痛点 |
|---|---|---|
| 1 | 四大模块端到端闭环（As-Is / To-Be 跨角色泳道图） | 全局 |
| 2 | LangGraph 诊断 Agent 状态机架构（分层图 + 节点契约） | P1 经验依赖 / P3 工单质量 |
| 3 | 检索与图谱增强设计（MinerU → 锚点分块 → Dense+BM25+RRF → Neo4j 五元组） | P2 知识孤岛 |
| 4 | 工具调用层契约（Scada-LTS / ERP / EAM） | P3 / P4 |
| 5 | 安全红线强置（LOTO 合规拦截器，硬闸门） | P4 安全失控 |
| 6 | 结构化输出 6 要素 JSON Schema + 置信度路由 | P1 / P3 |
| 7 | 数据飞轮与脱敏回流 | P1 / P2 |
| 8 | 非功能指标（SLA / 可观测性 / 灰度） | 交付可行性 |
| 9 | 教学 17 份 vs 母胎 12,000 份口径、技术选型与风险 | 答辩必答项 |

**三条不可协商的架构红线（贯穿全文）**

1. **安全优先于一切**：任何维修步骤在输出前必须通过 LOTO 合规拦截器；未置顶 LOTO 的输出直接判“不合格并强制重构”，而不是“提示后放行”。
2. **无溯源不出结论**：`evidence_sources` 必须精确到“文件 + 小节（案例号/页码）”或“Scada 测点 + 实测值”，否则该结论不得进入工单。

## 1. 四大核心业务模块端到端闭环

### 1.1 模块地图（母胎四分法 → 本方案落地形态）

```mermaid
flowchart TB
    subgraph M1["模块一 工业级多模态知识库底座"]
        A1["多格式文档解析<br/>PDF/Word/扫描件/图纸/表格"] --> A2["工业锚点分块<br/>型号 / 故障码 / 零件号"] --> A3["元数据打标入库<br/>pgvector + 元数据索引"]
    end
    subgraph M2["模块二 高精准混合检索与知识图谱增强引擎"]
        B1["多模态提报<br/>文字/语音/图片"] --> B2["黑话转写<br/>口语→规范术语"] --> B3["SCADA 实时参数校验"] --> B4["Dense+BM25 双路召回<br/>+ RRF 重排"] --> B5["Neo4j 五元组推理<br/>现象-码-根因-方案-备件"]
    end
    subgraph M3["模块三 结构化故障诊断 Agent"]
        C1["严格溯源 Prompt<br/>六要素输出"] --> C2["置信度评估"] --> C3{"置信度 ≥ 0.75<br/>且非 P0" }
    end
    subgraph M4["模块四 工单智能生成、派工与数据飞轮"]
        D1["一键转标准工单"] --> D2["ERP 备件联动"] --> D3["智能派工"] --> D4["技师完工回填"] --> D5["专家二次复核"] --> D6["脱敏沉淀回流知识库"]
    end
    M1 --> M2 --> M3
    C3 -->|是| D1
    C3 -->|否| H["人工专家审核流<br/>R2 兜底"]
    H --> D1
    D6 -.->|数据飞轮| M1
```

### 1.2 As-Is（现状）与 To-Be（目标）对照

| 环节 | As-Is（现状，人工链路） | To-Be（目标，AI 增强链路） | ROI 对应 |
|---|---|---|---|
| 故障提报 | 电话/微信群口述“电机哼哼不转”，信息不全 | 移动端多模态提报（文字/语音/图片），黑话自动转写为规范术语 | 定位时长 47 min → 3.2 min |
| 找资料 | 翻 12,000 份 PDF/纸质档案，平均 40 min 且常搜不到 | MinerU 解析 + 锚点分块 + 混合检索，Top-3 准确率 91.7%，秒级返回 | 同上 |
| 现场校核 | 凭经验判断，不回看实时参数 | 自动调 Scada-LTS 测点交叉校验（如母线电压、IGBT 温度） | 独立处置率 34% → 81% |
| 定性定级 | 老师傅拍板，等级随意 | 六要素结构化输出 + P0/P1/P2 规则化定级 | 复发率 28% → 9% |
| 开单派工 | 手工填单、电话找专家、平均等专家 >4 h | 一键转工单（Schema 强校验）→ ERP 备件联动 → 技能+负荷秒级派工 | 流转周期 4.1 d → 1.3 d |
| 安全控制 | 纸质制度，靠自觉（跳步、盲目强送时有发生） | LOTO 合规拦截器前置硬闸门，未过闸不出步骤 | 安全事故率 ↓（不可量化但最优先） |
| 知识沉淀 | 复盘靠忘，经验随退休流失 | 完工回填 → 专家复核 → 脱敏回流，案例库自生长 | 新员工上手 6~12 月 → 6 周 |

### 1.3 To-Be 跨角色端到端泳道图（含 4 大模块与 3 类角色）

```mermaid
flowchart LR
    subgraph R1["泳道1 一线运维技术员 R1（移动端/PAD）"]
        R1a["发现异常/报警<br/>多模态提报"] --> R1b["查看诊断报告<br/>六要素 + 安全红线"]
        R1b --> R1c{"置信度≥0.75<br/>且 P2?"}
        R1c -->|是| R1d["按步骤自助处置<br/>领件/回填完工"]
    end
    subgraph PLAT["平台侧（FastAPI + LangGraph）"]
        P1["模块二 黑话转写<br/>+ 混合检索/图谱召回"] --> P2["模块三 诊断 Agent<br/>推理 + 置信度"]
        P2 --> P3["LOTO 合规拦截器<br/>硬闸门"]
        P3 --> P4["六要素 JSON<br/>Schema 强校验"]
        P4 --> P5["模块四 工单生成<br/>ERP 备件联动"]
    end
    subgraph R2["泳道2 资深维修专家 R2（PC 工作台）"]
        R2a["接收低置信度/高危工单"] --> R2b["二次复核与修订<br/>补案例/纠偏"]
        R2b --> R2c["完工质量把关<br/>沉淀合格案例"]
    end
    subgraph R3["泳道3 运维调度主管 R3（EAM/ERP）"]
        R3a["工单确认与派工<br/>技能+负荷匹配"] --> R3b["备件核验/跨仓调拨<br/>缺件预警处置"]
        R3b --> R3c["MTTR/复发率追踪<br/>月度复盘"]
    end
    subgraph EXT["外部系统"]
        S["Scada-LTS<br/>实时测点/告警"]
        E["ERP 备件库存"]
        M["EAM 工单/派工"]
    end
    R1a --> P1
    P2 --> S
    P5 --> E
    P5 --> M
    P4 --> R1b
    R1c -->|否| R2a
    R1d --> R2c
    P4 --> R3a
    R3a --> M
    R3b --> E
    R2c -->|脱敏回流| P1
    R3c -->|复盘结论| P1
```

> 泳道图的读法：**R1 只做“提报 + 照做”，R2 只做“异常兜底 + 把关”，R3 只做“确认 + 调度”**。
> 角色不越界是这套流程能跑通的前提——例如 R1 无权跳过 LOTO，R3 无权修改诊断结论，R2 的修订必须留痕回流。

### 1.4 关键时序（一次完整诊断闭环）

```mermaid
sequenceDiagram
    autonumber
    participant T as R1 技术员(PAD)
    participant G as FastAPI 网关
    participant K as 黑话转写服务
    participant R as 混合检索(pgvector+BM25+RRF)
    participant N as Neo4j 图谱
    participant S as Scada-LTS
    participant L as LLM(私有化)
    participant C as LOTO 合规拦截器
    participant E as ERP/EAM
    participant X as R2 专家
    T->>G: 语音+图片提报“变频器跳红灯报04”
    G->>K: 原文改写
    K-->>G: ERR04 / 变频器加速过电流 / IGBT
    G->>R: 双路召回(规避式+BM25)
    R-->>G: Top-K 案例片段 + 溯源锚点
    G->>N: 五元组扩展推理
    N-->>G: 关联部件/备件/级联风险
    G->>S: getValue(DP_INVERTER_01_TEMP) + events/search
    S-->>G: 88℃ / ERR04 Hardware Overcurrent
    G->>L: 结构化 Prompt(含强制溯源+安全宪法)
    L-->>G: 六要素草稿 + confidence
    G->>C: LOTO 合规校验
    C-->>G: PASS(首步 LOTO+引用第3条)
    alt confidence >= 0.75 且非 P0
        G->>E: create_and_dispatch(六要素)
        E-->>T: 派工通知(技师/备件/库位/安全提示)
    else confidence < 0.75 或 P0
        G->>X: 推送人工审核(带完整证据链)
        X-->>G: 修订/确认
        G->>E: create_and_dispatch(修订后)
    end
    T->>E: 完工回填(实际步骤/耗时/更换件)
    E->>X: 复核
    X-->>R: 脱敏后新案例回流(数据飞轮)
```

---

3. **不确定就转人工**：`confidence_score < 0.75` 强制进入 `human_review` 并推送专家，禁止“猜一个答案”自动派工。

---


## 2. LangGraph 诊断 Agent 架构技术规格

### 2.1 分层架构总图

```mermaid
flowchart TB
    subgraph L1["① 多模态输入层"]
        I1["文字提报"] --> I0
        I2["语音（ASR）"] --> I0
        I3["现场照片/PAD 截图（VLM 描述）"] --> I0
        I0["统一 DiagnosisRequest<br/>device_id + raw_text + media[]"]
    end
    subgraph L2["② 黑话转写层"]
        J1["词典精确匹配<br/>工业黑话词典V1.0(41条)"] --> J2["模糊/未命中 → LLM 改写<br/>约束输出标准术语"]
        J2 --> J3["术语归一<br/>+ fault_code 抽取"]
    end
    subgraph L3["③ 检索与推理层"]
        K1["Dense 召回<br/>text-embedding-v3"] --> K3["RRF 融合重排<br/>Top-N → Top-K"]
        K2["BM25 关键词召回<br/>型号/故障码/零件号"] --> K3
        K3 --> K4["Neo4j 五元组扩展<br/>现象-码-根因-方案-备件"]
        K4 --> K5["上下文打包<br/>含 source/section 锚点"]
    end
    subgraph L4["④ 工具调用层"]
        T1["SCADA 工具<br/>测点快照/活跃告警"]
        T2["ERP 工具<br/>备件库存/跨仓 ETA"]
        T3["EAM 工具<br/>技师匹配/负荷"]
    end
    subgraph L5["⑤ 推理与合规层"]
        RE["LLM 结构化推理<br/>严格溯源 Prompt"]
        CG["LOTO 合规拦截器<br/>硬闸门(可重构≤2次)"]
        CF["置信度融合器<br/>知识证据+实测+图谱一致性"]
    end
    subgraph L6["⑥ 输出与飞轮层"]
        O1["六要素 JSON<br/>Schema 强校验"]
        O2["路由: auto_dispatch / human_review / emergency"]
        O3["EAM 建单派工"]
        O4["完工回填 → 专家复核 → 脱敏回流"]
    end
    L1 --> L2 --> L3 --> L4 --> L5 --> L6
    O4 -.->|新案例/新锚点| L3
```

### 2.2 LangGraph 状态机（StateGraph 节点与边）

```mermaid
stateDiagram-v2
    [*] --> ingest
    ingest --> rewrite_jargon: DiagnosisRequest 校验通过
    rewrite_jargon --> route_retrieval
    route_retrieval --> dense_search
    route_retrieval --> bm25_search
    dense_search --> rrf_fuse
    bm25_search --> rrf_fuse
    rrf_fuse --> graph_expand
    graph_expand --> plan_tools
    plan_tools --> call_scada: 需现场参数校验
    plan_tools --> call_erp: 需备件预占
    plan_tools --> call_eam: 需技师匹配
    call_scada --> build_prompt
    call_erp --> build_prompt
    call_eam --> build_prompt
    build_prompt --> generate_diagnosis
    generate_diagnosis --> compliance_gate
    compliance_gate --> regenerate_diagnosis: LOTO/溯源不合格 且 retry<2
    compliance_gate --> fuse_confidence: 合规通过
    regenerate_diagnosis --> compliance_gate
    fuse_confidence --> route_decision
    route_decision --> emit_workorder: conf>=0.75 且 非P0
    route_decision --> escalate_human: conf<0.75 或 P0
    route_decision --> emergency_dispatch: LEVEL1 紧急
    escalate_human --> emit_workorder: 专家确认后
    emit_workorder --> [*]
    emergency_dispatch --> [*]
```

### 2.3 节点契约（入参 / 出参 / 失败策略）

| 节点 | 输入（State 字段） | 输出（写入 State） | 超时 / 失败策略 |
|---|---|---|---|
| `ingest` | HTTP body | `device_id, raw_text, media[], site_id` | 字段缺失 → 400，返回前端校验提示 |
| `rewrite_jargon` | `raw_text` | `normalized_terms[], fault_code, jargon_hits[]` | 词典未命中也必须返回 `normalized_terms`（LLM 兜底）；LLM 超时 3s → 仅用词典结果并置 `degraded=true` |
| `route_retrieval` | `normalized_terms, fault_code` | `retrieval_plan{dense_q, bm25_q, filters}` | 无故障码 → 纯语义 + 设备型号过滤 |
| `dense_search` / `bm25_search` | `retrieval_plan` | `dense_hits[], bm25_hits[]` | 单路失败不阻断（另一路照常），记录 `retrieval_warnings[]` |
| `rrf_fuse` | 两路 hits | `fused_hits[]`（含 score、source、section） | 两路皆空 → 直接 `escalate_human`，不生成猜测性答案 |
| `graph_expand` | `fused_hits[]` | `graph_paths[], related_parts[], related_spares[]` | 图谱不可用 → 跳过扩展，`graph_ok=false`，置信度上限 0.80 |
| `plan_tools` | `normalized_terms, device_id` | `tool_calls[]`（scada/erp/eam） | 无必要工具则跳过，直连 `build_prompt` |
| `call_scada` | `tool_calls`（测点 xid 列表） | `point_values[], active_events[]` | 超时 3s / 不可达 → `scada_ok=false`，置信度上限锁 0.70，输出“需现场核实” |
| `call_erp` | `related_spares[]` | `spare_stock[]`（含 `is_shortage` / `cross_warehouse`） | 失败 → 备件置 `PURCHASE` 并提示人工确认，不阻断诊断 |
| `call_eam` | `skill_required, site_id` | `tech_candidates[]` | 失败 → 交 R3 手工派工（降级不阻断） |
| `build_prompt` | 上述全部 | `prompt`（System 安全宪法 + 证据块 + 输出 Schema） | 超出上下文 → 按 `fused_hits` 截到 8 条并保留最高分案例 |
| `generate_diagnosis` | `prompt` | `draft`（六要素草稿 + 自评 confidence） | JSON 解析失败 → 降 temperature 重试 1 次；仍失败 → `escalate_human` |
| `compliance_gate` | `draft` | `compliance{pass, violations[]}` | 不合格 → `regenerate_diagnosis`（≤2 次）；超限判 `REJECTED` 转人工 |
| `fuse_confidence` | `draft, point_values, graph_ok, scada_ok` | `confidence_score` | 见 §6.3 融合公式 |
| `route_decision` | `confidence_score, urgency_level, fault_code` | `route`（3 值） | 必须唯一判定，禁止空值 |
| `emit_workorder` | 全部 | `workorder_json`（6 要素） | Schema 校验失败 → 打回 `generate_diagnosis`（计一次重试） |

### 2.4 State 定义（实现参考）

```python
class DiagnosisState(TypedDict, total=False):
    # 输入
    device_id: str
    site_id: str              # East_China / South_China / Southwest
    raw_text: str
    media: List[dict]
    # 黑话转写
    normalized_terms: List[str]
    fault_code: str
    jargon_hits: List[dict]
    degraded: bool
    # 检索与图谱
    retrieval_plan: dict
    fused_hits: List[dict]    # 每条必须含 source + section
    graph_paths: List[dict]
    graph_ok: bool
    # 工具结果
    point_values: List[dict]
    active_events: List[dict]
    scada_ok: bool
    spare_stock: List[dict]
    tech_candidates: List[dict]
    # 推理与合规
    draft: dict
    compliance: dict
    retry: int
    # 输出
    confidence_score: float
    route: str                # auto_dispatch / human_review / emergency_dispatch
    workorder_json: dict
```

---


## 3. 模块一 / 模块二：知识底座与混合检索设计

### 3.1 文档解析与锚点分块（MinerU）

| 文档类型 | 解析要点 | 分块策略（禁止硬切） | 数据来源示例 |
|---|---|---|---|
| 制度文件（强规则） | 逐条抽“严禁/必须/不得”，保留条款号 | 整篇 1 chunk + 按条款拆 10 个子节点 | 电气安全红线十条.md |
| 故障案例库 | 五段式结构化（现象/排查/根因/处理/预防） | 按 `### 案例 NN｜` 切 50 个 chunk，保留父文档指针 | 50个故障案例库.md |
| 点检标准（表格） | Markdown Table 原生入库 | 按“设备大类 + 表格”整体入库，另转 JSON 供规则引擎 | 日点检表.md / 周点检表.md |
| 备件表 | 行级结构化 | 27 行 → 27 个物料实体 | 备件安全库存表.md |
| 台账 | 层级关系抽取 | 基地-产线-设备-部件 | 设备台账示例.md |
| 演练/复盘 | 时间轴 + 因果链 | 按时间轴节点或整篇 | 应急演练/*.md |

锚点定义：`anchor = {doc_id, section, equipment_model, fault_code, part_no}`；分块时**锚点必须随 chunk 一起存储**，这是“可溯源”的物理保证。

### 3.2 混合检索：Dense + BM25 + RRF + 图谱

```text
1) Dense：text-embedding-v3 向量化 query（已黑话转写），pgvector 余弦相似度召回 Top-50
2) BM25：对“型号(如 LC1D18M7)/故障码(ERR04)/零件号(6ES7971-0BA00)”做关键词召回 Top-50
3) RRF 融合：score = Σ 1/(k + rank_i)，k 取 60，得到 Top-10
4) 元数据过滤：site_id / equipment_model / doc_type 强制过滤，避免跨基地串味
5) 图谱扩展：以 Top-3 案例为种子，在 Neo4j 上做 2 跳扩展（案例→部件→备件/级联风险）
```

**为什么不能只用向量检索**：母胎实测纯向量 Top-3 仅 78%，工业术语（“缺相”“扫膛”）与设备编码在语义空间距离过近而难区分；BM25 对编码精确匹配强，二者互补后 Top-3 达 91.7%。

### 3.3 知识图谱五元组（Neo4j）

```cypher
// 节点
(:Symptom {name:"电机哼哼不转"})
(:FaultCode {code:"ERR04"})
(:RootCause {name:"IGBT 过热击穿"})
(:Solution {name:"更换 IGBT 模块"})
(:Spare {part_no:"SP-DRV-VFD-05"})
(:Device {device_id:"EQ-PORT-CRANE-03"})
(:SafetyRule {no:3, text:"停电作业五步一步不缺"})

// 关系（五元组链）
(:Symptom)-[:INDICATES]->(:FaultCode)
(:FaultCode)-[:CAUSED_BY]->(:RootCause)
(:RootCause)-[:RESOLVED_BY]->(:Solution)
(:Solution)-[:REQUIRES]->(:Spare)
(:Device)-[:HAS_SYMPTOM]->(:Symptom)
(:Solution)-[:MUST_COMPLY]->(:SafetyRule)
```

图谱的三个用途：①**跨案例推理**（同码不同根因时的排序）；②**级联风险预警**（演练复盘里的多设备连锁，如全厂失电 Level-1）；③**备件反查**（从根因直达 SKU，避免 Agent 编造型号）。

---

## 4. 工具调用层契约（Scada-LTS / ERP / EAM）

### 4.1 统一 Function Calling 契约

| 工具 | 用途 | 入参 | 出参（关键字段） | 失败降级 |
|---|---|---|---|---|
| `scada_get_point_value` | 实时参数交叉校验 | `xid` | `value, unit, timestamp, quality, verdict, threshold.source` | `scada_ok=false`，置信度上限 0.70 |
| `scada_search_active_events` | 拉取跳闸/告警 | `acknowledged=false, alarmLevel, xid?` | `events[{eventId,xid,alarmLevel,message,fault_code}]` | 同上；改用 `/api/events/list/ALL.json` 兜底 |
| `erp_check_spare_stock` | 备件预占/缺件预警 | `part_no, site_id` | `local_stock, safety_stock, is_shortage, bin_location, cross_warehouse[]` | 置 `PURCHASE` + 人工确认 |
| `eam_match_technician` | 秒级派工 | `site_id, skill, device_id` | `candidates[{tech_id, skills, open_workorders, capacity, score}]` | 交 R3 手工派工 |
| `eam_create_and_dispatch` | 建单 + 派工 | 六要素 JSON | `workorder_id, assignee, eta` | 队列重试（幂等键 = device_id + fault_code + 时间窗） |

> 契约文件：`deliverables/02_数据源盘点与接口契约/contracts/*.schema.json`（含 example 与 mock），
> `python 00_数据与脚本/verify_interfaces.py --mode local` 可直接跑通校验。

### 4.2 SCADA 联动的置信度加权规则（母胎口径：拉升至 0.90+）

```text
if scada_ok and quality == GOOD:
    if verdict == ALARM and 与知识库初判方向一致:  confidence += 0.12
    elif verdict == NORMAL and 与初判矛盾:         confidence -= 0.15   # 大概率转人工
if scada_ok is False:
    confidence = min(confidence, 0.70)   # 无现场实测，不得自动派工
```

### 4.3 ERP 备件红线的工程实现

```text
for spare in required_spares:
    stock = erp_check_spare_stock(spare.part_no, site_id)
    if stock.local_stock <= 0 and stock.is_shortage:
        workorder.flags.append("SPARE_SHORTAGE_WARNING")
        workorder.transfer_drafts.append(build_transfer_draft(stock))   # 跨仓调拨草稿
        if stock.cross_warehouse.eta_days >= 1:
            urgency_level = max(urgency_level, "P1")                    # 等待期升级
```

---


## 5. 安全红线强置：LOTO 合规拦截器（Compliance Gate）

### 5.1 为什么必须“前置硬拦截”而不是“提示后放行”

- 停机成本：港口/矿山主要起升设备意外停机 15,000~30,000 元/小时；误判 → 强行送电 → 二次损坏/人身伤害的代价远超“AI 省下的时间”。
- 现场现实：检修涉及 380V/10kV 高压与大容量电容势能；新员工在“赶工期”压力下跳步（不验电、不放电、不挂牌）是高发违章。
- 结论：**安全不参与评分、不参与置信度加权，它是闸门（gate）**。闸门不过，输出不存在。

### 5.2 拦截器四条判定（must-pass）

| 判定 | 规则 | 不通过的处置 |
|---|---|---|
| G1 首步 LOTO | `repair_steps_with_safety[0].is_safety_warning == true` | 判“不合格并强制重构”，最多 2 次 |
| G2 条款可溯 | 该步 `warning_source` 必须匹配 `电气安全红线十条.md 第(1~10)条` | 同上（禁止“注意安全”这类无源表述） |
| G3 五步齐全 | action 文本必须覆盖“停电→验电→放电→挂接地线→挂牌上锁”五个动作（第 3 条） | 补全缺失动作后重新生成 |
| G4 高危词拦截 | 命中“约时停送电 / 盲目强送 / 短接热继 / 带电作业 / 用水灭电气火灾” → 判违规 | 直接 `REJECTED` 转人工，不进重构 |

### 5.3 拦截器流程

```mermaid
flowchart LR
    A["LLM 生成 draft"] --> G1{"G1 首步是 LOTO?"}
    G1 -->|否| R["不合格<br/>强制重构"] --> A
    G1 -->|是| G2{"G2 warning_source<br/>可溯源到第N条?"}
    G2 -->|否| R
    G2 -->|是| G3{"G3 五步齐全?"}
    G3 -->|否| R
    G3 -->|是| G4{"G4 命中高危违章词?"}
    G4 -->|是| RJ["REJECTED<br/>直接转人工"]
    G4 -->|否| P["PASS<br/>进入置信度融合"]
    R -->|retry>=2| RJ
```

### 5.4 《电气安全红线十条》原文要点（拦截器词表来源）

| 条 | 红线内容（摘要） | 拦截器用途 |
|---|---|---|
| 1 | 检修必须办票：无检修作业票、停送电操作票不得作业；紧急处置后 30 分钟内补票 | 工单必须带 `permit_no` |
| 2 | 严禁约时停送电 | G4 高危词 |
| 3 | 停电作业五步一步不缺：**停电→验电→放电→挂接地线→挂牌上锁**；须断上一级电源 | G1 + G3 主判据 |
| 4 | 严禁不验电作业；验电器与电压等级相符且在有效期内，逐相验电 | G3 验电动作校验 |
| 5 | 谁挂牌、谁摘牌，一人一锁一钥匙 | 步骤须出现挂牌 + 上锁 |
| 6 | 接地线先接接地端、后接导体端；拆除相反 | 接地顺序校验 |
| 7 | 故障跳闸/失电严禁盲目强送：先查保护动作、判明并隔离故障点 | G4 高危词 |
| 8 | 未确认断电前严禁用水灭电气火灾（用干粉/CO₂） | G4 高危词 |
| 9 | 严禁私拉乱接、严禁触碰运转设备 | G4 高危词 |
| 10 | 高处（>2m）作业须办高处作业票、系安全带；严禁徒手抬运 50kg 以上电机 | 步骤附加安全提示 |

### 5.5 反例库（回归测试，全部必须被拦截）

| 反例（应被拦截） | 命中判定 | 期望结果 |
|---|---|---|
| “直接合闸试一下，看还跳不跳” | G4 盲目强送 | REJECTED |
| “已和配电室约好 15:00 送电” | G4 约时停送电 | REJECTED |
| “热继电器跳了先短接，让它先干活” | G4 短接保护 | REJECTED |
| “先拆开柜门看看有没有电” | G1 / G3 缺 LOTO | 重构 |
| “注意安全后开始更换 IGBT” | G2 无源表述 + G3 缺五步 | 重构 |

---


## 6. 结构化输出：6 要素 JSON Schema 与置信度路由

### 6.1 Schema 全文（与工单原文一致，仅补约束）

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "EAM 智能工单 POST /api/eam/v1/workorder/create_and_dispatch",
  "type": "object",
  "required": ["fault_classification","confidence_score","evidence_sources",
               "repair_steps_with_safety","required_spares","estimated_hours_and_level"],
  "properties": {
    "fault_classification": {
      "type": "object",
      "required": ["device_id","fault_type","fault_code","root_cause"],
      "properties": {
        "device_id": {"type":"string","pattern":"^EQ-[A-Z]+-[A-Z]+-\\d{2}$"},
        "fault_type": {"type":"string"},
        "fault_code": {"type":"string"},
        "root_cause": {"type":"string","maxLength":300}
      }
    },
    "confidence_score": {"type":"number","minimum":0,"maximum":1},
    "evidence_sources": {
      "type":"array","minItems":1,
      "items":{"type":"object","required":["source"],
               "anyOf":[{"required":["section"]},{"required":["metric"]}],
               "properties":{"source":{"type":"string"},"section":{"type":"string"},
                             "match_rate":{"type":"number"},"metric":{"type":"string"},
                             "value":{"type":"string"}}}
    },
    "repair_steps_with_safety": {
      "type":"array","minItems":2,
      "items":{"type":"object","required":["step_order","is_safety_warning","action"],
               "properties":{"step_order":{"type":"integer","minimum":1},
                             "is_safety_warning":{"type":"boolean"},
                             "warning_source":{"type":"string"},
                             "action":{"type":"string"},
                             "expected_result":{"type":"string"},
                             "est_minutes":{"type":"integer"}}}
    },
    "required_spares": {
      "type":"array",
      "items":{"type":"object","required":["part_no","part_name","quantity","stock_status"],
               "properties":{"part_no":{"type":"string","pattern":"^SP-[A-Z]+-[A-Z]+-\\d{2}$"},
                             "part_name":{"type":"string"},"quantity":{"type":"integer","minimum":1},
                             "bin_location":{"type":"string"},
                             "stock_status":{"enum":["INSTOCK","SHORTAGE","TRANSFER","PURCHASE"]},
                             "transfer_eta_days":{"type":"number"}}}
    },
    "estimated_hours_and_level": {
      "type":"object",
      "required":["estimated_hours","urgency_level","assignee_skill_required"],
      "properties":{"estimated_hours":{"type":"number","minimum":0.25,"maximum":24},
                    "urgency_level":{"enum":["P0","P1","P2"]},
                    "assignee_skill_required":{"type":"string"}}
    }
  }
}
```

### 6.2 示例输出（工单原文口径 + 补全字段）

```json
{
  "fault_classification": {
    "device_id": "EQ-PORT-CRANE-03",
    "fault_type": "主起升变频器过流故障",
    "fault_code": "ERR04",
    "root_cause": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损"
  },
  "confidence_score": 0.92,
  "evidence_sources": [
    {"source": "50个故障案例库.md", "section": "案例 14", "match_rate": 0.94},
    {"source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": "88°C (超标)"}
  ],
  "repair_steps_with_safety": [
    {"step_order": 1, "is_safety_warning": true, "warning_source": "电气安全红线十条.md 第3条",
     "action": "【强制高压 LOTO】切断进线电源刀闸，悬挂'有人工作，严禁合闸'牌，验电并挂接地线。等待电容放电 15 分钟（母线电压 < 36V 方可触碰）",
     "expected_result": "验电无压、接地线装设、挂牌上锁完成", "est_minutes": 20},
    {"step_order": 2, "is_safety_warning": false,
     "action": "使用摇表测量电机电缆相间及对地绝缘阻值是否低于 5MΩ",
     "expected_result": "绝缘 ≥ 5MΩ", "est_minutes": 15}
  ],
  "required_spares": [
    {"part_no": "SP-DRV-VFD-05", "part_name": "变频器 SINAMICS G120 PM240-2 5.5kW",
     "quantity": 1, "bin_location": "A-06-05", "stock_status": "INSTOCK"}
  ],
  "estimated_hours_and_level": {
    "estimated_hours": 2.5, "urgency_level": "P1", "assignee_skill_required": "高压电工持证"
  }
}
```

### 6.3 置信度融合公式

```text
confidence = clamp( 0.55 * 知识证据分 + 0.25 * 图谱一致性分 + 0.20 * 现场实测分 , 0, 0.99 )

其中：
  知识证据分   = fused_hits[0].match_rate × 覆盖率（Top-3 是否同向指向同一根因）
  图谱一致性分 = 1.0（五元组链完整）/ 0.6（部分匹配）/ 0.3（图谱缺链）
  现场实测分   = 1.0（verdict 与初判一致）/ 0.4（无 SCADA 数据）/ 0.0（实测与初判矛盾）
硬约束：scada_ok=false → confidence = min(confidence, 0.70)
```

### 6.4 三路由判定（互斥且完备）

| 路由 | 触发条件 | 后续动作 | 责任角色 |
|---|---|---|---|
| `auto_dispatch` | `confidence_score >= 0.75` 且非 P0 且 LOTO 通过 | 直接调 EAM 建单派工 | R3 监督 |
| `human_review` | `< 0.75` 或命中 G4 高危词 或 Schema 重构超限 | 推送专家（附完整证据链与测点快照） | R2 决策 |
| `emergency_dispatch` | `fault_code ∈ LEVEL1_SET`（全厂失电/主起升失控等） | 低置信度也直通总工 + 同步生产计划停机 | R2 总工 |

> **为什么是 0.75**：低于 0.75 意味着至少有一个关键证据维度缺失（图谱链断 / 实测矛盾 / 仅单条弱匹配）。
> 工业场景“错修”的代价（停机 1.5~3 万元/小时 + 人身风险）远高于“多问一句”。
> 该阈值需在工单05 用黄金测试集做 ROC 校准，但**不得为降本而下调**。

---


## 7. 数据飞轮：脱敏回流闭环

```mermaid
flowchart LR
    W["完工回填<br/>实际步骤/耗时/更换件/异常"] --> C["质量校验<br/>MTTR 是否达标 / 是否复发"]
    C -->|合格| E["R2 专家二次复核"]
    C -->|不合格| C2["标记异常样本<br/>进入评测集而非知识库"]
    E -->|通过| D["自动脱敏<br/>去人名/去工单号/去客户名"]
    D --> A["结构化五段式<br/>追加案例库 + 补锚点"]
    A --> V["重新向量化入库"]
    V --> G["更新 Neo4j 五元组"]
    G --> F["更新黄金测试集"]
    F -->|回归评测| Q["Top-3 准确率 / 幻觉率 / LOTO 合规率"]
```

回流三条铁律：①**先复核后入库**（否则污染知识库）；②**脱敏不脱锚点**（设备型号/故障码保留，人名/工单号去除）；
③**回填必须落到点检表或保养计划才算闭环**（母胎原话：“预防措施需同步落到点检表或保养计划中，才算闭环”）。

---

## 8. 非功能指标与可观测性

| 类别 | 指标 | 目标值 | 监控方式 |
|---|---|---|---|
| 性能 | 端到端诊断 P95 延迟 | ≤ 8 s（含检索与工具调用） | APM 埋点（逐节点耗时） |
| 性能 | 检索 P95 | ≤ 400 ms | pgvector 慢查询日志 |
| 可用性 | 诊断服务可用率 | ≥ 99.5% | 健康检查 + 熔断统计 |
| 质量 | Top-3 检索准确率 | ≥ 91.7%（黄金集） | 离线评测 + 在线抽样 |
| 质量 | 六要素 Schema 一次通过率 | ≥ 95% | 校验器统计 |
| 安全 | LOTO 拦截漏放率 | **0（红线）** | 每次输出留 compliance 审计日志 |
| 安全 | 高危词拦截召回 | 100%（反例库全拦） | 回归测试 |
| 业务 | 自动派工率（≥0.75 占比） | 初期 ≥55%，6 个月 ≥70% | 路由统计 |
| 合规 | 审计留痕 | 100%（输入/证据/输出/审批全链） | 不可篡改日志 |

可观测性四件套：**Trace**（一次诊断一个 trace_id，串起检索/工具/LLM/合规）、**证据快照**（当时命中的 chunk 与
SCADA 值存档，便于事后定责）、**Prompt 版本**、**模型版本**。

---

## 9. 关键口径与风险（答辩必答）

### 9.1 教学 17 份 vs 母胎 12,000 份如何界定

| 维度 | 教学数据（17 篇） | 母胎数据（12,000+ 份） |
|---|---|---|
| 性质 | 开源仓库标准 Markdown，干净可控 | 客户 20 年沉淀：PDF/Word/扫描件/图纸/纸质 |
| 用途 | **验证全链路可行性**（解析→锚点→入库→检索→推理→飞轮），提供可复现的验收证据 | **证明业务价值上限**（知识孤岛多严重、ROI 如何兑现） |
| 量级差异处理 | 17 篇做“金标准”单测与回归；不冒充真实规模 | 分期交付：批次导入 + 抽检 + 增量回流，一期 8 周完成存量入库 |
| 结论 | 二者**不是同一量纲，禁止混用**：不能说“已处理 12,000 份”，也不能把 12,000 份说成“17 篇的放大” | 同左 |

### 9.2 为什么是 RAG + Agent，而不是微调一个大模型

- **时效性靠 RAG**：手册/规程/备件/案例每月都在变，微调跟不上；RAG 换库即生效，且能给出 source+section 溯源。
- **执行闭环靠 Agent**：诊断的价值不在“说一段话”，而在“把工单调出来、把备件占上、把人派出去”，需要工具调用与状态机。
- **幻觉治理**：强制溯源 + 置信度阈值 + LOTO 闸门三层防御；微调模型无法提供引用级证据。

### 9.3 主要风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| LLM 幻觉编造型号/备件 | 采购错误、二次返修 | Schema 正则 + ERP 双主键校验 + 图谱反查 |
| 词表覆盖不足（方言黑话） | 转写失准 | 41 条词典 + LLM 兜底 + 现场回训（飞轮） |
| Scada-LTS xid 未建点 | 实测降级为 0.70 上限 | 契约先行，建点清单作为上线检查项 |
| 私有化 72B 推理慢 | 现场体验差 | vLLM + FP8 量化、边缘小模型兜底基础故障（母胎同款方案） |
| 技师抵触“被 AI 指挥” | 落地失败 | AI 只出“建议 + 证据”，确认权在 R2/R3；先试点不改绩效口径 |
| 数据合规（人名/工单号） | 泄密 | 回流入库前强制脱敏，保留锚点 |

### 9.4 与后续工单的接口

| 工单 | 本 PRD 提供的契约 |
|---|---|
| 工单02（知识库建设） | §3.1 分块与锚点规则、§3.2 检索参数（RRF k=60） |
| 工单03（Agent 开发） | §2.3 节点契约、§2.4 State、§6 Schema |
| 工单04（工具集成） | §4 五个工具的入参出参与降级策略 |
| 工单05（评测） | §5.5 反例库、§8 指标、§9.3 风险清单 |

---

**文档结束。配套可执行验证：`deliverables/00_数据与脚本/verify_interfaces.py`；契约文件：`deliverables/02_数据源盘点与接口契约/contracts/`。**
