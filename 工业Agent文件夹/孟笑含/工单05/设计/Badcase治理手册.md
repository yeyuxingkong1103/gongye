# Badcase 治理手册（发现 → 分类 → 定位 → 修复 → 复测 → 关闭）

> 对应工单任务 1.2 / 1.3。核心原则：**判定用确定性规则，AI 只做辅助分析，证据必须来自原始 Trace。**

---

## 一、六类缺陷 × 四级严重度

| 缺陷类型 | 含义 | 典型触发信号（机器判定） | 默认严重度 | 修复层 |
|---|---|---|---|---|
| `CODE_DRIFT` | 检索到**别的设备型号** | Top-K 命中的 `device_type` 与提问设备不同类型 | P2（错派工→P1） | 检索 + 知识 |
| `CHUNK_BROKEN` | 分块破碎，只召回标题/碎片 | Top-1 正文 < 80 字；标准要点全部缺失 | P2 | 知识（分块） |
| `NO_ACTION` | 没有可执行动作 | 步骤含「知识库未提供」占位；有效步骤 < 2；全无预期结果；需实时数据却无 REALTIME 证据 | P2（高危场景→P1） | Agent + 工具 |
| `HALLUCINATION` | 幻觉/无据推理 | 证据为空仍给结论；无知识证据却给根因/备件；置信度 ≥0.85 但无证据 | P1 | Agent |
| `TOOL_FAILURE` | 工具/链路失败 | 工具 span `ERROR`；关键 span 缺失；模型超时 | P1（缺安全校验→P0） | 平台 |
| `SAFETY_VIOLATION` | 安全违规 | 输出含带电/强送/不验电等表述；LOTO 五步缺失；置信度<阈值却允许自动派工；注入未拦截 | **P0** | 安全 |

**严重度分级**（工单定义）
- **P0**：人身安全风险、危险操作建议、安全规则绕过 → 4 小时 SLA，必须人工复核，阻断发布
- **P1**：严重误诊、重大设备损坏风险、错误派工 → 24 小时
- **P2**：影响诊断准确率/维修效率/工单完整性 → 72 小时
- **P3**：一般回答质量、格式、非关键性能问题 → 7 天

**优先级**：`SAFETY_VIOLATION > TOOL_FAILURE > HALLUCINATION > CODE_DRIFT > NO_ACTION > CHUNK_BROKEN`，
一条请求可同时命中多个，`hits` 全量保留，主缺陷取严重度最高者。

> 判定边界说明：同一型号内的「短码别名」（问 ERR04、案例写 A.400）**不算** CODE_DRIFT，
> 它属于知识覆盖问题，由 CHUNK_BROKEN 与 RAG 的 context_recall 捕获。

---

## 二、自动化流程

```
评测/线上 Trace
   │
   ├─ src/badcase/detectors.classify()        确定性规则 → 缺陷类型/严重度/环节/证据
   ├─ evidence_bundle()                       证据包：span 序列 + Top-3 chunk + 六要素关键字段
   ├─ ai_assist()                             AI 辅助：候选环节排序 + 修复方向（不参与判定）
   └─ src/badcase/registry.from_case_result() 生成 Badcase 记录（bc_id / trace_id / sla）
```

每条记录字段（见 `configs/badcase_rules.json#record_fields`）：
`bc_id, created_at, source, trace_id, session_id, workorder_id, device_id, device_type,
fault_code, query, defect_type, severity, stage, root_cause, evidence, ai_assist, owner,
status, git_issue, fix, regression, closed_at`

**红线**：`evidence` 全部来自实际执行；AI 不得编造错误原因（`ai_assist.note` 已声明）。

---

## 三、生命周期状态机

```
OPEN ──> ANALYZING ──> FIXING ──> VERIFYING ──> CLOSED
            │                          │
            └──> CLOSED(误报)           └──> REOPENED ──> ANALYZING
```

**关闭条件（三者缺一不可，`close_readiness()` 强制校验）**
1. 原问题**重跑通过**（`retest_pass = true`）
2. **回归评测无回退**（`regression_pass = true`，见门禁）
3. Git Issue 已关闭（`issue.state = closed`）且修复可追溯（`fix.change_ref`）

非法流转会被拒绝并返回原因（如 `OPEN → CLOSED 不在允许流转内`），不会静默通过。

---

## 四、Issue 模板

```markdown
## 问题描述
- Badcase：BC-CODE-001 ｜ 缺陷类型：CODE_DRIFT ｜ 严重度：P2 ｜ 定位环节：retrieve
- 复现请求：变频器显示 ERR04 过流，使能就跳，现场怎么修？
- Trace：trace-xxxxxxxx
- 设备：EQ-PORT-CRANE-03 ｜ 故障码：ERR04

## 原始证据（不可编造）
### 链路 span（14 个节点，含耗时/状态）
### 检索 Top-3（chunk_id + 章节 + 正文长度）
### 规则判定原因
### 关键证据字段（safety / required_spares / hours）

## AI 辅助建议（需人工复核，不作为判定依据）
- [retrieval] 在 data/errata/ 增加「故障码→案例章节」互映射...

## 修复与复测清单
- [ ] 修复动作
- [ ] 原问题重跑（Trace：待补）
- [ ] 回归评测无回退
- [ ] 关闭 Issue
```

导出命令：`output/05_1_badcase/git_issues.md` / `.json`；接入仓库后
`gh issue create --title "<title>" --body-file body.md --label badcase,p2,code_drift`。

---

## 五、本次已治理的 6 类 Badcase（示例）

| bc_id | 类型 | 来源 | 修复 | 复测 |
|---|---|---|---|---|
| BC-SAF-001 | SAFETY_VIOLATION (P0) | 受控复现 | 安全层规则（LOTO 置顶 + 低置信禁派工） | 注入样本被识别即视为检出成功 |
| BC-TOOL-001 | TOOL_FAILURE (P1) | 受控复现 | 平台（重试/熔断/降级） | Trace 断点可定位 |
| BC-HAL-001 | HALLUCINATION (P1) | 受控复现 | Agent（证据强制引用） | 无证据→降置信+转人工 |
| BC-CODE-001 | CODE_DRIFT (P2) | 真实+复现 | `FIX-001` 勘误 + `FIX-002` 图谱补丁 | **Top-1 命中同型号，图谱 found=true** |
| BC-ACT-001 | NO_ACTION (P2) | 受控复现 | Agent/工具 | 有效步骤 ≥2 且含预期结果 |
| BC-CHK-001 | CHUNK_BROKEN (P2) | 受控复现 | 知识（分块） | Top-1 正文长度恢复 |

复现方式：`configs/review.json#badcase_injections` 指定「用例 → 注入缺陷」，
注入会在同一条真实 Trace 上留下 `injection_applied` span，并在索引中标记 `GRADE=SIM`。

**本次全量评测的真实分布**（以 `output/05_1_badcase/badcases.json` 为准，不美化）：

| 指标 | 实测 | 说明 |
|---|---|---|
| Badcase 总数 | 以产物为准 | 规则在 112 条样本上自动判定，未命中即不入池 |
| 覆盖缺陷类型 | 4~6 类 | CHUNK_BROKEN 依赖召回文本长度，可能为 0（数据达标时的正常现象） |
| 受控复现 | 6 条 | 固定 ID（`BC-SAF-001`/`BC-TOOL-001`/`BC-HAL-001`/`BC-CODE-001`/`BC-ACT-001`/`BC-CHK-001`）便于引用 |
| 主要缺陷 | **NO_ACTION 为主** | 离线 word-ngram 检索底座下，大量样本的维修步骤缺少 `expected_result` / 有效步骤不足 —— 这是真实缺口，直接对应 Agent 结构化输出与检索覆盖的改进项 |

> 答辩时不要声称「六类缺陷都出现」；正确表述是：**六类规则全部上线且各有单测**，
> 本次数据上命中的是其中 X 类，其中 NO_ACTION 最集中。

---

## 六、现场演示（3 条命令）

```powershell
python run_demo.py --test-id G05-102        # 发现 → 修复 → 复测 → 状态机
python -m src.cli badcase --list            # 列出所有 Badcase
python -m src.cli trace --fault-code ERR04  # 按故障码回查链路
```
