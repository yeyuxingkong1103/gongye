# 系统业务流程图与 Agent 架构技术规格书（PRD）

> 交付物编号：01-04　｜　工单01【产业认知型】第三节：产业 Know-how 解析与架构设计
> 文档版本：V1.0　｜　编写日期：2025-11-27　｜　密级：内部
> 关联文件：[母胎产品业务解构与ROI业务账核算报告.md](母胎产品业务解构与ROI业务账核算报告.md)、[工业数据源盘点清单与Scada-LTS接口契约.md](工业数据源盘点清单与Scada-LTS接口契约.md)、[工业黑话与规范术语映射词典V1.0.json](工业黑话与规范术语映射词典V1.0.json)

---

## 一、产品目标与范围

### 1.1 目标

| 编号 | 目标 | 可量化验收 |
|---|---|---|
| G1 | 一线技师用"车间黑话 + 故障短码"即可获得可执行的排故指导 | 短码类问题 Top-3 命中率 ≥ 92%（混合检索） |
| G2 | 输出必须可溯源、可执行、可安全合规 | 100% 输出含文档+章节溯源；100% 含 LOTO 前置步骤 |
| G3 | 诊断结论直接转成可派工的标准工单 | 6 要素 JSON 100% 通过 Schema 校验；派工耗时 < 3 s |
| G4 | 完工数据回流形成知识飞轮 | 每张工单触发一次"预防措施"候选入库 |

### 1.2 范围（In / Out）

| 在范围内 | 不在范围（本阶段） |
|---|---|
| 多模态知识库底座、混合检索、图谱增强、诊断 Agent、工单派工闭环 | 设备预测性维护（PdM）建模、备件需求预测算法 |
| Scada-LTS / ERP / EAM 工具调用与契约 | ERP/EAM 真实系统改造（只做契约对接与 Mock） |
| 安全红线合规拦截 | 视频/图像缺陷识别的模型训练（只做接口预留） |

### 1.3 角色故事（User Story）

- 作为**一线技师**，我希望用"变频器跳红灯报 04"这样的大白话提问，就能拿到"先断电挂牌 → 测什么 → 换什么件"的步骤，这样我不用翻 12,000 份手册。
- 作为**调度主管**，我希望诊断结论直接变成带技能要求、备件、工时的工单，这样我不用来回打电话确认。
- 作为**资深专家**，我希望系统把置信度低的单子挑出来给我，其余不要打扰我，这样我能从"救火"转为"带教"。

---

## 二、端到端业务流程（Mermaid 泳道图）

```mermaid
flowchart LR
    subgraph 一线技师
        A1[发现报警/停机] --> A2[语音+照片+短码提报]
        A6[按步骤检修] --> A7[完工回填 换件/工时/实测]
    end
    subgraph 诊断Agent
        A2 --> B1[黑话转写与实体抽取]
        B1 --> B2[混合检索 Dense+BM25]
        B2 --> B3[图谱五元组推理]
        B3 --> B4[SCADA 实测交叉校验]
        B4 --> B5[安全 LOTO 拦截]
        B5 --> B6[生成 6 要素诊断 JSON]
    end
    subgraph 外部系统
        B4 -.-> C1[(Scada-LTS 点值/告警)]
        B6 --> C2[(ERP 备件核销)]
        C2 --> C3[(EAM 建单派工)]
    end
    subgraph 调度与专家
        B6 --> D1{置信度 ≥0.75?}
        D1 -- 是 --> D2[自动派工]
        D1 -- 否 --> D3[转人工专家审核]
        D3 --> D2
        D2 --> A6
        A7 --> D4[专家二次复核]
    end
    subgraph 数据飞轮
        D4 --> E1[脱敏沉淀]
        E1 --> E2[(知识库重建索引)]
        E2 -.-> B2
    end
```

> 对应静态图：`03_跨角色业务泳道图.png`；四大模块图：`02_四大模块端到端流程图.png`。

---

## 三、LangGraph 诊断 Agent 技术规格

### 3.1 状态机总览

```mermaid
stateDiagram-v2
    [*] --> intake
    intake --> normalize: 用户提问/告警触发
    normalize --> retrieve: 黑话→规范术语
    retrieve --> graph_reason: Top-K 片段
    graph_reason --> scada_verify: 候选根因
    scada_verify --> safety_guard: 实测参数
    safety_guard --> compose: LOTO 校验通过
    safety_guard --> retrieve: 校验失败且重试<2
    safety_guard --> handover: 重试≥2 或置信度<0.75
    compose --> dispatch: 6 要素 JSON
    dispatch --> [*]
    handover --> [*]
```

### 3.2 节点规格

| 节点 | 输入 | 处理逻辑 | 输出（写入 State） | 失败策略 |
|---|---|---|---|---|
| `intake` | 用户文本 / 图片 / 告警事件 | 统一封装为 `FaultQuery`（设备号、现象、代码、来源） | `query` | 缺设备号时追问一次 |
| `normalize` | `query` | 词典 56 组黑话映射 + 正则抽代码（ERR\d{2}、KM\d、QF\d、BF） | `normalized_terms`、`codes` | 词典未命中则保留原文并标记 `unmatched` |
| `retrieve` | `normalized_terms` | Dense（bge-1024）+ BM25 双路召回，RRF 融合取 Top-8 | `chunks`（含 doc/section/score） | 无结果 → 走 `handover` |
| `graph_reason` | `codes` | Neo4j 五元组（故障-报警码-根因-方案-备件）多跳 | `root_cause_candidates` | 图谱缺失 → 降级为纯 RAG |
| `scada_verify` | `device_id`、`candidates` | 调 Scada-LTS 取相关测点，按《周点检表》阈值判定 | `measured`、`confidence` | 接口超时 → 置信度上限压到 0.74（强制人工） |
| `safety_guard` | `repair_steps` | 校验第 1 步是否 LOTO 五步、是否含数值（15min/<36V）、是否含危险词 | `safety_passed` | 不通过 → 回 `retrieve` 重构，最多 2 次 |
| `compose` | 以上全部 | 按 6 要素 Schema 组装 JSON | `workorder_json` | Schema 校验失败 → 修复字段后重试 1 次 |
| `dispatch` | `workorder_json` | 调 ERP 核备件 → 调 EAM 建单派工 | `workorder_no`、`assignee` | EAM 失败 → 返回草稿并告警 |

### 3.3 置信度计算规则

$$
C = 0.45 \cdot s_{retrieval} + 0.25 \cdot m_{graph} + 0.20 \cdot v_{scada} + 0.10 \cdot k_{safety}
$$

**中文拆解**：
1. $s_{retrieval}$：Top-1 片段与问题的余弦相似度归一值（0~1）；
2. $m_{graph}$：图谱是否命中"故障码→根因"路径（命中 1，部分命中 0.5，未命中 0）；
3. $v_{scada}$：实测值是否支持候选根因（支持 1，冲突 0，无数据 0.5）；
4. $k_{safety}$：安全步骤完整度（LOTO 五步齐全 1，缺项 0.5，缺失 0）；
5. 加权求和得 $C$；`C < 0.75` 强制转人工，`C ≥ 0.75` 自动派工。

> 设计意图：把"检索分数"权重压到 0.45，避免"文本很像但现场参数冲突"的误判；SCADA 校验与安全完整度合计 0.30，体现"现场事实优先"。

### 3.4 6 大要素输出 JSON Schema（摘要）

完整定义见 `研发/代码/schemas/workorder_6elements.schema.json`：

| 要素 | 字段 | 类型 | 约束 |
|---|---|---|---|
| ① 故障分类 | `fault_classification.device_id / fault_type / fault_code / root_cause` | object | 四个字段必填，`fault_code` 匹配 `^(ERR\d{2}\|[A-Z]{2}\d+)$` 或"无代码" |
| ② 置信度 | `confidence_score` | number | 0~1，<0.75 时 `dispatch_mode` 必须为 `MANUAL_REVIEW` |
| ③ 溯源 | `evidence_sources[]` | array | ≥1 条，每条含 `source` 与 `section`/`metric`，禁止空数组 |
| ④ 维修步骤 | `repair_steps_with_safety[]` | array | ①`step_order` 连续；②首条 `is_safety_warning=true`；③`warning_source` 必须指向红线文件条款 |
| ⑤ 备件 | `required_spares[]` | array | 含 `part_no`、`quantity`、`bin_location`、`stock_status`（INSTOCK/TRANSFER/ORDER） |
| ⑥ 工时与等级 | `estimated_hours_and_level.estimated_hours / urgency_level / assignee_skill_required` | object | `urgency_level ∈ {P0,P1,P2}` |

### 3.5 结构化输出示例（真实场景：主起升变频器 ERR04）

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
    { "source": "50个故障案例库.md", "section": "案例 21", "match_rate": 0.94 },
    { "source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": "88.0℃（阈值 85℃，超标）" }
  ],
  "repair_steps_with_safety": [
    { "step_order": 1, "is_safety_warning": true, "warning_source": "电气安全红线十条.md 第3条",
      "action": "【强制高压 LOTO】断开上一级电源刀闸→验电→挂接地线→挂牌上锁，等待母线电容放电 ≥15 分钟，实测残压 <36V 方可开柜" },
    { "step_order": 2, "is_safety_warning": false,
      "action": "用 500V 兆欧表测输出电缆 U/V/W 相间及对地绝缘，应 ≥5MΩ" },
    { "step_order": 3, "is_safety_warning": false,
      "action": "检查 IGBT 散热器温度与风扇运转，红外测温确认温差 ≤15K" }
  ],
  "required_spares": [
    { "part_no": "SP-INV-IGBT-03", "part_name": "IGBT 模块 FF450R12KE4", "quantity": 1,
      "bin_location": "A-02-08", "stock_status": "INSTOCK" }
  ],
  "estimated_hours_and_level": {
    "estimated_hours": 2.5, "urgency_level": "P1", "assignee_skill_required": "高压电工持证"
  },
  "spare_shortage_warning": false,
  "dispatch_mode": "AUTO"
}
```

---

## 四、功能需求清单

| 编号 | 功能 | 说明 | 优先级 | 验收标准 |
|---|---|---|---|---|
| FR-01 | 黑话/短码归一 | 56 组词典 + 正则抽取代码 | P0 | 抽取准确率 ≥95%（50 条抽样） |
| FR-02 | 混合检索 | Dense+BM25+RRF，Top-8 召回 | P0 | 短码类 Top-3 命中 ≥92% |
| FR-03 | 图谱推理 | 五元组多跳，深度 ≤3 | P1 | 案例 01-50 根因覆盖率 ≥90% |
| FR-04 | SCADA 校验 | 8 个核心测点，超阈值升置信度 | P0 | 校验耗时 P95 ≤300 ms |
| FR-05 | 安全拦截 | LOTO 强置 + 危险动作黑名单 | P0 | 100% 拦截缺 LOTO 的输出 |
| FR-06 | 6 要素输出 | Schema 校验 + 置信度分流 | P0 | Schema 通过率 100% |
| FR-07 | 备件联动 | ERP 核验 + 缺件预警 + 调拨草稿 | P0 | 缺件场景 100% 标记 |
| FR-08 | 智能派工 | 技能标签 + 负荷度匹配 | P0 | 派工耗时 ≤3 s |
| FR-09 | 完工回填与飞轮 | 预防措施回写点检/保养计划 | P1 | 每单生成 1 条候选预防项 |
| FR-10 | 白盒可观测 | 每步耗时、Token、召回片段留痕 | P1 | 全链路 trace 可导出 |

## 五、非功能需求

| 类别 | 要求 |
|---|---|
| 性能 | 在线诊断 P95 ≤ 8 s；SCADA 校验 P95 ≤ 300 ms；派工 ≤ 3 s |
| 可用性 | SCADA/ERP/EAM 任一故障时降级：置信度上限 0.74，转人工 |
| 安全 | 全链路 HTTPS；Scada 凭证不进日志；工单数据脱敏后回流 |
| 合规 | 输出必须引用《电气安全红线十条》条款；审计日志留存 180 天 |
| 可观测 | 结构化日志（trace_id）、每节点耗时、召回片段与分数 |
| 可扩展 | 文档解析后端、向量库、图谱库均可插拔（MVP 用 FAISS/Milvus Lite，生产换 Milvus 集群/Neo4j） |

## 六、验收标准（对应工单01 交付物红线）

| 交付物 | 红线要求 | 本仓库落点 |
|---|---|---|
| 母胎产品业务解构与 ROI 业务账 | 还原 3 类角色 + 4 大痛点；6 大 ROI 100% 对齐 | 本报告第一节 / 第二节 |
| 工业数据源盘点清单与 Scada-LTS 接口契约 | 8 目录 17 份文件建档；产出可执行 Python/Curl 验证用例与 Schema；ERP 备件预占与 EAM 派发 Mock | `设计/…xlsx/.json`、`研发/代码/scada_connector`、`erp_eam_mock`、`schemas` |
| 工业黑话与规范术语映射词典 V1.0 | ≥30 组"黑话↔术语↔故障码↔元器件" | 56 组 |
| 系统业务流程图与 Agent 架构技术规格书 | 含 As-Is/To-Be 泳道图、LangGraph 状态机图、6 要素完整 JSON Schema | 本节 Mermaid + `04_LangGraph诊断Agent技术架构图.png` + Schema 文件 |

## 七、AI 工具在架构设计环节的用法

1. **网页逆向**：Web Reader MCP 抓取母胎产品页 → 大模型按"角色/痛点/模块/ROI"四层输出 → 人工校准数字；
2. **源码逆向**：Cursor 扫描 `Scada-LTS-develop` 的 `PointValueAPI.java` / `EventsAPI.java`，直接产出 OpenAPI 3.0 描述，避免手抄错误；
3. **图与文档同源**：`generate_diagrams.py` 把架构定义画成分层图，改结构只改一处；
4. **验收**：所有 AI 产出必须能被脚本复算（文件数、字符数、ROI 数值、Schema 校验），不能复算的一律视为草稿。
