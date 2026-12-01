# 业务流程与 Agent 架构技术规格书（PRD）

> 工单 01 交付物序号 4（对应《交付物与最低强制验收标准》第 4 项）
> 内容：端到端跨角色业务重构泳道图（As-Is / To-Be）、LangGraph 诊断 Agent 架构技术规格图、六要素 JSON Schema、安全红线规则、黑话映射说明。

---

## 一、As-Is 跨角色业务流程（智能化前）

```mermaid
flowchart LR
    subgraph 现场["一线技师"]
        A1[日常点检发现异常] --> A2[凭经验判断或翻找纸质手册]
        A2 --> A3[电话找资深专家]
        A3 --> A4[等待专家介入 平均超过4小时]
    end
    subgraph 专家["资深专家"]
        B1[接电话 凭记忆给建议] --> B2[重复故障每次从头排查]
    end
    subgraph 调度["运维调度主管"]
        C1[手工填写工单] --> C2[线性审批]
        C2 --> C3[电话问备件库存]
        C3 --> C4[按经验派工 无技能标签匹配]
    end
    A4 --> B1
    B2 --> A4
    A4 --> C1
    C4 --> A1
```

痛点定位：经验断层（专家 52 岁退休潮）、知识孤岛（12,000+ 文档平均查找 >40 分钟）、响应迟缓（>4 小时）、工单孤岛（手工填报、派工错误与二次返修）。

---

## 二、To-Be 端到端跨角色业务重构泳道图

```mermaid
flowchart LR
    subgraph T["一线技师"]
        T1[语音/文字/拍照提报 故障现象与代码] --> T2[查看带溯源的诊断报告]
        T2 --> T3[确认并一键转工单]
        T8[接收派工 按安全步骤维修] --> T9[完工回填 实际原因/步骤/备件/照片]
    end
    subgraph RAG["工业增强RAG与图谱"]
        R1[黑话转写与Query标准化] --> R2[Dense+BM25双路召回]
        R2 --> R3[RRF融合与Reranker重排]
        R3 --> R4[Neo4j五元组推理]
    end
    subgraph SCADA["SCADA/ERP工具层"]
        S1[实时测点与活跃告警] --> S2[阈值交叉校验]
        E1[ERP备件库存与跨仓查询] --> E2[缺件预警与调拨草稿]
    end
    subgraph AG["诊断Agent"]
        G1[多源证据融合] --> G2[根因推理与置信度]
        G2 --> G3[安全红线校验]
        G3 --> G4{置信度 ≥ 0.75 且无高风险?}
        G4 -- 否 --> G5[转人工专家审核]
        G4 -- 是 --> G6[输出六要素结构化JSON]
    end
    subgraph EX["资深专家"]
        X1[审核低置信度/高风险案例] --> X2[确认结论并沉淀经验]
    end
    subgraph DM["运维调度主管/EAM"]
        M1[工单预填与必填校验] --> M2[资质硬过滤+技能/负荷匹配]
        M2 --> M3[主管审批后派工]
        M3 --> M4[状态机流转与事件通知]
        M4 --> M5[专家复核完工结果]
        M5 --> M6[脱敏后回流知识库与黄金集]
    end
    T1 --> R1
    R4 --> G1
    S2 --> G1
    E1 --> G1
    G5 --> X1
    X2 --> G6
    G6 --> T2
    T3 --> M1
    E2 --> M1
    M3 --> T8
    T9 --> M5
    M6 --> RAG
```

---

## 三、LangGraph 诊断 Agent 架构技术规格图

```mermaid
flowchart TB
    subgraph IN["多模态输入层"]
        I1[文字/语音转写/拍照OCR] --> I2[设备编号与故障码提取]
    end
    subgraph BLACK["黑话转写层"]
        I2 --> H1[黑话映射字典匹配]
        H1 --> H2[规范术语+故障代码+元器件代号]
    end
    subgraph DOC["解析与检索层"]
        D1[MinerU版面解析 表格/图纸/安全框保留] --> D2[工业语义锚点分块]
        D2 --> D3[Milvus/Qdrant向量库]
        D3 --> D4[BM25故障码/元器件倒排索引]
        D4 --> D5[Neo4j图谱五元组]
    end
    subgraph TOOL["工具调用层"]
        P1[SCADA实时测点/活跃告警]
        P2[ERP备件库存/跨仓调拨]
        P3[EAM工单创建/派工状态]
    end
    subgraph GRAPH["LangGraph Agent状态机"]
        N1[输入节点] --> N2[黑话意图节点] --> N3[知识检索节点]
        N3 --> N4[SCADA查询节点] --> N5[证据融合节点] --> N6[根因推理节点]
        N6 --> N7[置信度判断节点] --> N8[安全校验节点] --> N9{转人工?}
        N9 -- 是 --> N10[interrupt人工审核节点]
        N9 -- 否 --> N11[结构化JSON输出节点]
        N10 --> N11
        N11 --> N12[工单生成与派工节点]
    end
    subgraph OUT["输出与飞轮层"]
        O1[六要素JSON诊断报告] --> O2[ERP/EAM业务闭环]
        O2 --> O3[完工回填 专家复核 脱敏沉淀]
        O3 --> D3
        O3 --> D5
    end
    H2 --> N2
    D5 --> N5
    P1 --> N4
    P2 --> N12
    P3 --> N12
    N12 --> O1
```

### 3.1 强类型 State 字段规格

| 字段 | 类型 | 用途 |
|---|---|---|
| `session_id` / `thread_id` | str | Checkpointer 持久化与中断恢复锚点 |
| `device_id` / `raw_query` / `normalized_query` | str | 原始输入与黑话转写结果 |
| `retrieved_evidence` | list[dict] | RAG Top-3 证据（含来源、章节、相似度、Chunk ID） |
| `graph_result` | list[dict] | Neo4j 关系路径与原始证据 |
| `scada_data` | dict | 测点值、时间戳、推导质量位、data_status(REAL/MOCK) |
| `root_cause` / `confidence_score` | list[dict] / float | 候选根因（状态：已确认/待验证）与置信度 |
| `safety_check` | dict | 安全规则命中结果、是否含 LOTO 首步 |
| `current_node` / `human_review_state` | str / dict | 当前执行节点、审核人/时间/结论 |
| `step_count` / `tool_call_count` | int | 最大 20 步 / 15 次工具调用，超限强制转人工 |

### 3.2 节点异常治理统一策略

- 检索：Reranker 超时 3s、重试 ≤2，失败降级为 RRF 结果并标记 `reranker_status=fallback`。
- SCADA：超时 5s、重试 ≤2 指数退避，失败降级为历史测点或标记不可用并降低证据等级。
- ERP：接口异常返回"库存状态未知"，阻断自动派工，不假定库存充足。
- 所有节点统一 Trace 结构：`trace_id / span_id / 节点名 / 起止时间 / 耗时 / 状态 / Token / 证据摘要`。

---

## 四、六要素结构化诊断 JSON Schema

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "IndustrialFaultDiagnosisV1",
  "type": "object",
  "required": ["fault_classification", "confidence_score", "evidence_sources",
               "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"],
  "properties": {
    "fault_classification": {
      "type": "object",
      "required": ["device_id", "fault_type", "fault_code", "root_cause"],
      "properties": {
        "device_id": {"type": "string"},
        "fault_type": {"type": "string"},
        "fault_code": {"type": "string"},
        "root_cause": {"type": "array", "items": {"type": "object"}}
      }
    },
    "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
    "evidence_sources": {
      "type": "array", "minItems": 1,
      "items": {
        "type": "object",
        "required": ["source", "evidence_type"],
        "properties": {
          "source": {"type": "string", "description": "文件名#案例号或测点XID"},
          "section": {"type": "string"},
          "metric": {"type": "string"},
          "value": {},
          "unit": {"type": "string"},
          "data_status": {"type": "string", "enum": ["REAL", "MOCK", "HISTORICAL"]},
          "evidence_type": {"type": "string", "enum": ["HISTORICAL_CASE", "SCADA_REALTIME", "GRAPH_PATH", "MANUAL_REVIEW"]}
        }
      }
    },
    "repair_steps_with_safety": {
      "type": "array", "minItems": 1,
      "items": {
        "type": "object",
        "required": ["step_order", "is_safety_warning", "action"],
        "properties": {
          "step_order": {"type": "integer"},
          "is_safety_warning": {"type": "boolean"},
          "warning_source": {"type": "string"},
          "action": {"type": "string"}
        }
      }
    },
    "required_spares": {"type": "array", "items": {"type": "object"}},
    "estimated_hours_and_level": {
      "type": "object",
      "required": ["estimated_hours", "urgency_level", "assignee_skill_required"],
      "properties": {
        "estimated_hours": {"type": "number"},
        "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
        "assignee_skill_required": {"type": "string"}
      }
    }
  }
}
```

**强制约束**：

- 第一步 `is_safety_warning=true` 且 `action` 必须含停电/隔离/挂牌/验电/放电/接地要素，否则判为不合格并强制重构。
- `confidence_score < 0.75` 或存在高风险操作时，必须进入人工审核节点，不得直接进入派工。
- `evidence_sources` 每项必须可反查到具体文件或测点，禁止无来源结论；历史案例不得当作当前设备事实。

---

## 五、LOTO 安全红线规则库（源自教学包《电气安全红线十条.md》）

| 条款 | 规则 | 校验动作 |
|---|---|---|
| 第 1 条 | 检修必须办票，无作业票/操作票不得作业（紧急先处置后 30 分钟内补票） | 维修步骤首段提示"先办票" |
| 第 2 条 | 严禁约时停送电 | 输出禁止出现"约时送电"表述 |
| 第 3 条 | 停电作业五步：停电→验电→放电→挂接地线→挂牌上锁，且断上一级电源 | 首步必须含五步关键词 |
| 第 4 条 | 严禁不验电作业；验电器等级匹配且在有效期内、逐相验电 | 高压作业步骤必含"验电" |
| 第 5 条 | 谁挂牌谁摘牌，一人一锁一钥匙 | 涉挂牌步骤必含该约束 |
| 第 6 条 | 接地线先接接地端后接导体端，拆除顺序相反 | 接地步骤校验顺序 |
| 第 7 条 | 故障跳闸/失电严禁盲目强送 | 失电场景禁止"直接试送" |
| 第 8 条 | 未确认断电前严禁用水灭电气火灾 | 火灾场景用干粉/CO₂ |
| 第 9 条 | 严禁私拉乱接、严禁触碰运转设备 | 检修前置停机确认 |
| 第 10 条 | 高处作业办票系安全带；严禁徒手抬运 50kg 以上电机 | 高处/搬运场景提示 |

> 教学包条款为示例汇编，正式使用须按本厂两票制度与 GB 26860 等现行规程校核修订。

---

## 六、工业黑话与规范术语映射

完整 30+ 组映射见 `工业黑话与规范术语映射词典.json`，示例：

| 车间口语/黑话 | 规范电气工程术语 | 关联代码/元器件 | 案例锚点 |
|---|---|---|---|
| 汇川变频器跳红灯报04 | 变频器加速运行过电流故障 | ERR04 / IGBT | 案例 14/21 |
| 接触器打火吸不上 | 交流接触器主触头烧蚀/线圈欠压 | KM1 / 辅助触点 | 案例 02/12 |
| 电机哼哼不转且发烫 | 三相异步电动机缺相运行 | 缺相断相 / 热继电器 | 案例 02 |
| PLC从站红灯闪烁掉线 | PROFINET 现场总线通信中断 | BF红灯 / 屏蔽层接触 | 案例 32 |

---

## 七、关键设计决策说明（答辩用）

1. **为何 RAG + Agent**：时效性与私域知识靠 RAG（检索可溯源、知识可更新），执行闭环靠 Agent（工具调用、状态机、人工介入、业务写操作审批）。只做 RAG 会"只聊天不干活"，只做 Agent 会凭空生成。
2. **为何 LOTO 强制前置**：涉及 380V/10kV 高压与大容量电容势能，未放电残压可致命；安全规则必须是确定性校验，不交给大模型自觉。
3. **为何置信度 <0.75 必须转人工**：低置信度意味着证据冲突或缺失，工业场景误诊代价远高于人工成本；母胎案例也以阈值机制抑制幻觉。
4. **17 份与 12,000 份口径**：教学包是母胎知识资产的结构化缩比样本，用于方法可复现验证；指标基线引用母胎公示值，实测指标在教学包重跑。
