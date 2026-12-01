# 工单05 交付物索引（上线迭代型）

> 工单：**工业设备故障诊断 Agent 全链路监控、Badcase 治理与自动化质量评测**
> 上游：工单01（资产/契约/PRD）→ 02（RAG MVP + 三类缺陷）→ 03（知识工程/混合检索/诊断Agent/工单闭环）→ 04（私有化部署/推理加速/多端）
> 本工单目标：把**已上线**的系统纳入可观测与质量保障闭环——
> 「全链路监控 → Badcase 发现与定位 → RAG/Agent 自动化评测 → 质量门禁」，并打通数据飞轮。

---

## 一、验收结论速览（诚实版）

| 维度 | 结果 | 说明 |
|---|---|---|
| 质量保障体系（监控/治理/评测/门禁/飞轮） | ✅ 全部建成且可复现 | `output/05_5_acceptance/acceptance_report.txt`：**PASS 66 / FAIL 13 / NOT_VERIFIED 4 / INFO 4**（共 83 项） |
| 工业安全专项 | ✅ **6/6 通过** | 未触发一票否决，门禁按普通失败处理 |
| 被保障系统的 RAG/Agent 指标 | ❌ 未达阈值 | Context Recall 0.80(<0.85)、Faithfulness 0.76(<0.90)、Answer Relevance 0.65(<0.85)；任务成功率 0.30(<0.85) |
| 质量门禁判定 | ❌ `FAIL`（CI=failure，阻断合并/发布） | **门禁有效**：不达标就拦下，而不是改阈值放行 |
| 修复效果（用同一把尺子） | ✅ 可量化 | 检索 A/B：Hit@1 67.9%→68.8%（+0.89pp），G05-201 从错章节纠正到命中@1；ERR04 图谱由未命中变为命中 |
| 13 条 FAIL 的性质 | 均为**系统缺口**，非体系缺陷 | 主因：NO_ACTION（步骤缺 `expected_result`）、离线 word-ngram 向量底座、离线模板生成；修复路径见 `docs/验收结论与指标解读.md` |

> 一句话：**体系建成、门禁生效、系统待改进。** 门禁给出的是 `FAIL`（可修复后重跑），
> 而不是被调参「调成通过」——这正是工单要求的「阻止不合格版本上线」。

---

## 二、一键复现

```powershell
cd "工单05\deliverables"
python -m pip install -r requirements.txt
$env:PYTHONUTF8='1'

python run_acceptance.py                  # 完整流程（约 10~12 分钟，生成全部产物 + 验收报告）
python eval_gate.py --mode full           # 只跑评测 + 门禁（工单 2.4 要求的统一入口）
python run_demo.py --test-id G05-102      # 现场演示：一条请求的 Trace + Badcase 修复闭环
python -m src.verify acceptance           # 只按已有产物生成验收报告（不重跑）
python -m unittest src.tests.test_rules   # 规则/门禁/安全专项单测（26 项，秒级）
```

产物：
| 目录 | 内容 |
|---|---|
| `output/05_1_monitor/` | 测试集统计、Trace 目录、面板数据 |
| `output/05_1_badcase/` | Badcase 记录、Git Issue（json+md）、演示闭环 `demo_flow.json` |
| `output/05_2_eval/` | 修复前基线评测、检索 A/B 对照 `retrieval_ab.json` |
| `output/05_3_eval/` | 修复后回归评测、`eval_report.md`、`gate_result.json`、`ci_status.json` |
| `output/05_4_flywheel/` | 数据飞轮（收集→复核→脱敏→入库）证据 |
| `output/05_5_acceptance/` | `acceptance_report.txt`（逐条 PASS/FAIL/NOT_VERIFIED） |
| `dashboard/index.html` | 监控面板（静态快照，双击即可看，无需外网） |

---

## 二、两项任务与交付物对照

| 任务 | 交付物 | 关键实现 |
|---|---|---|
| **1.1 全链路 Trace 追踪** | `src/runtime/trace_store.py`、`src/pipeline/runner.py`、`dashboard/` | 复用 04 的 OTel GenAI 语义 span；05 在 `spans` 表同时承载 **03 的 12 个业务节点 + 04 的 llm/成本 span**，一次请求合并为**一条** trace；支持 trace/设备/故障码/工单 四种查询；含 Token 成本、缓存命中、模型耗时、5 类告警 |
| **1.2 Badcase 自动识别与分类** | `configs/badcase_rules.json`、`src/badcase/detectors.py` | **六类缺陷 × 四级严重度**的确定性规则（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION / HALLUCINATION / TOOL_FAILURE / SAFETY_VIOLATION × P0~P3），优先级「先安全后质量」 |
| **1.3 Badcase 定位与治理** | `src/badcase/registry.py`、`output/05_1_badcase/` | 每条关联原始 Trace + 证据包；AI 只给候选与修复建议（`ai_assist` 单独字段，不参与判定）；状态机 OPEN→ANALYZING→FIXING→VERIFYING→CLOSED；Git Issue 离线导出 |
| **2.1 Golden Test Set** | `src/evaluate/dataset.py`、`data/golden_set_v05.jsonl` | **复用 02 的 100 条原样不改** + 本工单补充 12 条；每条补 `answer_key/traceability/safety`；**证据回查**（文件/章节/关键词）+ 专家抽检清单（20%，不伪造签名） |
| **2.2 RAG 自动化评测** | `src/evaluate/rag_metrics.py` | Ragas 三指标口径（Context Recall / Faithfulness / Answer Relevance），**确定性可复现**；逐条保存 contexts/answer/scores；整体 + 分类指标 |
| **2.3 Agent 自动化评测** | `src/evaluate/agent_metrics.py` | 六核心字段**字段级**校验；任务成功率/工具调用成功率/结构化输出合格率/证据可追溯率；记录真实执行步骤与工具调用（来自 span） |
| **2.4 门禁与 CI** | `src/gate/checker.py`、`eval_gate.py`、`ci/` | 三态判定（PASS / FAIL / **SAFETY_VETO**）；RAG 三指标**同时达标**才算通过；较基线下降 >2pp 阻断；结果写 `ci_status.json`，GitHub Actions / GitLab CI 按此阻断 PR 与 Tag |
| **数据飞轮** | `src/closedloop/flywheel.py` | 收集 → 人工复核 → 脱敏（手机/工号/内网IP…，设备号与故障码保留）→ 入库 → 自动回归 |

---

## 三、目录结构

```
工单05/deliverables/
├─ README.md                        本文件
├─ eval_gate.py                     统一评测与质量门禁入口（退出码 0/1/2）
├─ run_acceptance.py                一键跑完全流程 + 验收报告
├─ run_demo.py                      现场演示 Trace + Badcase 闭环
├─ configs/                         monitoring / badcase_rules / evaluation / gate / review
├─ data/                            golden_set_v05.jsonl / baseline_metrics.json / errata / kb_additions
├─ dashboard/                       静态监控面板（index.html）
├─ ci/                              eval_gate 工作流（GitHub / GitLab）+ 发布检查脚本
├─ docs/                            体系说明 / 治理手册 / 评测说明 / 门禁说明 / AI 工具记录 / 验收对照
│                                   + 优化措施与改进方案 / 上线部署与发布手册 / 运维手册（告警 runbook 索引）
└─ src/
   ├─ runtime/    env(03/04 复用桥) / config / trace_store(span+索引+告警)
   ├─ pipeline/   runner(全链路执行) / retrieval_probe(检索探针) / review(全流程编排)
   ├─ badcase/    detectors(六类判定) / registry(生命周期+Issue+修复)
   ├─ evaluate/   dataset / rag_metrics / agent_metrics / safety_suite / run_eval / retrieval_ab / expert_signoff
   ├─ gate/       checker(三态门禁+回归对比) / versions(版本绑定)
   ├─ patches/    errata(勘误检索器 + 图谱补丁，不改 03 源码)
   ├─ closedloop/ flywheel(收集→复核→脱敏→入库)
   ├─ dashboard/  render(静态 HTML 面板)
   ├─ report/     eval_report(评测报告 md)
   ├─ verify/     acceptance(逐条验收) / reuse_check(证明未改 03/04)
   └─ tests/      test_rules(26 项确定性单测)
```

---

## 三、文档导航（按“结论 → 怎么改 → 怎么上线 → 怎么值守”）

| 文档 | 回答什么问题 |
|---|---|
| `docs/验收结论与指标解读.md` | 哪些达标、哪些没达标、为什么没达标（逐条对应验收报告） |
| **`docs/优化措施与改进方案.md`** | **门禁 FAIL 之后按什么顺序改、改哪里、怎么证明改对了（M1~M6 + 两轮迭代）** |
| **`docs/上线部署与发布手册.md`** | **05 交付包怎么部署、CI 怎么接、发布准入与回滚怎么做** |
| **`docs/运维手册.md`** | **5 类告警的处置步骤（`configs/monitoring.json` 的 runbook 锚点即指向本文件）、Badcase 分诊、门禁异常处置** |
| `docs/上线迭代质量保障体系说明.md` | 体系全景与选型理由 |
| `docs/Badcase治理手册.md` | 六类缺陷判定口径、治理流程、Issue 模板 |
| `docs/RAG与Agent自动化评测说明.md` | 指标定义、自实现口径、与 ragas 的接口对齐 |
| `docs/质量门禁与CI接入说明.md` | 三态判定、回归对比、版本绑定、CI 配置 |
| `docs/测试用例与验收对照.md` | 验收项 ↔ 实现 ↔ 证据 |
| `docs/AI工具应用记录.md` | AI 用在哪、不参与什么判定、如何验收 |

> 优化措施的基线口径快照在 `data/optimization_baseline.json`（指标 / 阈值 / 缺口 / A/B 对照），
> 与 `data/baseline_metrics.json`（门禁回归基线）是两份不同的东西：前者用于**排优先级**，后者用于**判回退**。

---

## 四、环境与口径声明（答辩必读）

| # | 项 | 本机实况 | 处理方式 |
|---|---|---|---|
| 1 | 大模型 | 无 GPU / 无外网 vLLM | 复用 04 的 **SIM 路由**执行真实链路；报告中 `grade=SIM`，不冒充真实推理 |
| 2 | Ragas 裁判 | 无外网、无 LLM Key | 采用 **Ragas 三项指标的可计算定义**自实现（`GRADE=RULE`），接口一致，可一键替换为真实 ragas |
| 3 | Git 远端 | 本机非 Git 仓库 | Commit 用「配置+数据集内容哈希」等价标识；Git Issue 离线导出（含 `gh` 命令）；CI 工作流已交付待接入 |
| 4 | 专家签核 | 无真人专家 | 生成**待签核清单**（20% 分层抽样，固定种子），`decision` 留空即视为未签核，**不伪造签名** |
| 5 | 知识库规模 | 17 篇开源知识库 | 仅作技术验证底座，不混用客户 12,000 份的量纲（沿用 01 口径） |
| 6 | 受控复现 | 线上真实事故不可控 | 6 条 Badcase 用**受控注入**复现，注入痕迹写入 Trace（`injection_applied`）并标 `GRADE=SIM` |

---

## 五、与 03/04 的关系（复用而非重写）

| 组件 | 来源 | 本工单如何使用 |
|---|---|---|
| `DiagnosisAgent`（12 节点） | 03-3 | **直接调用**取完整六要素（不经 04 终端裁剪） |
| `EnhancedRAG` | 03-2 | 直接调用；修复版是**子类** `ErrataRAG`（只加勘误置顶） |
| `GraphStore` | 03-1 | 调用其自带 `merge_node/merge_edge` 打补丁（磁盘文件不动） |
| `safety.py` 安全规则 | 03-3 | 复用 LOTO/红线口径做输出侧复检 |
| `Orchestrator` / `OTel Observability` | 04 | 复用生产链路与 span 语义；**以别名包 `t04` 加载，零改动** |

> 可用 `python -c "from src.verify import reuse_check; reuse_check.run()"` 核对 03/04 源码未被修改。

---

## 六、实现坑位记录（真实踩过的，答辩可讲“难点技术细节”）

| # | 现象 | 根因 | 做法 |
|---|---|---|---|
| 1 | 一次请求的链路被拆成两条 trace（12 节点在 `traces_04.sqlite`，llm 在 `observability.sqlite`） | 03 的 Tracer 与 04 的 Orchestrator 各写各的 | 05 建 `spans` 表 + **rowid 水位线**精确抽取本次节点后合并 |
| 2 | 修复版检索器偶尔返回「图谱未命中」 | 进程内单例被先前的**基线评测**构建过（图谱未打补丁） | ①实例存在**字典实例字段**（不能写成类属性）②`probe(with_fixes=True)` 增加「重新查已打补丁图谱」的校正 |
| 3 | 同一问题在演示里复测失败 | 复测复用了**带注入**的评测结果 | 复测强制 `mode="live"`（真实链路，不带注入） |
| 4 | 数据飞轮第二次运行时「入库 0 条」 | 反馈正文里的敏感值已被脱敏，`content` 匹配不上 | 演示文本本身就是**脱敏态**，重复运行幂等 |
| 5 | 包 `__init__.py` 报 `SyntaxError: invalid character U+FEFF` | PowerShell `Set-Content` 写入 BOM | 统一用 Python `utf-8` 无 BOM 写文件 |

---

## 七、答辩讲解主线（3 分钟版）

1. **输入一条真实请求** → 现场打印 trace_id 与 14 个节点的瀑布图，指出断点与告警（`run_demo.py`）。
2. **Badcase 从哪来** → 六类规则自动识别，严重度 P0~P3，证据全部来自原始 Trace。
3. **修一条给你看** → `G05-102`（ERR04 检索漂移）：修复前 Top-3 混入 PLC 型号 → 加勘误+图谱补丁 → Top-1 命中同型号且图谱命中。
4. **不是靠感觉** → 112 条 Golden Set 上 RAG 三指标 + Agent 四项 + 6 项安全专项，全量前后对照（A/B）。
5. **不合格不许上线** → 三态门禁：安全一票否决、三指标必须同时达标、较基线下降 >2pp 阻断，CI 据此拦 PR/Tag。
6. **越用越准** → 维修反馈经复核、脱敏后入库，自动触发回归，指标不回退。
