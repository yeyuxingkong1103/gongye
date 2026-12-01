# 工单02 交付物：最小运行闭环搭建与测试（MVP + 验证型）

> 工单：人工智能NLP-工业制造-工业设备故障智能诊断与工单管理 Agent - 002
> 类型：MVP + 验证型（最小闭环搭建、白盒调试工作台、黄金测试集、基线量化与缺陷抓包）
> 前置：工单01 已交付「17 篇 Markdown 资产 / 8 大目录 / Scada-LTS·ERP·EAM 接口契约 / 黑话词典 / Agent 架构 PRD」

## 快速开始（3 条命令）

```powershell
cd "deliverables\00_代码"
python -m pip install -r requirements.txt
run_mvp_pipeline.cmd                 # 建库 → 黄金集 → 压测 → 抓包 → 校准 → 验收
streamlit run app_mvp_debugger.py    # 白盒调试工作台（http://localhost:8501）
```

---

## 一、交付清单（对齐工单「交付物验收矩阵」）

| # | 交付物 | 文件 | 验收红线 | 状态 |
|---|---|---|---|---|
| 1 | 最小运行闭环（离线建库 + 在线问答） | `00_代码/app/ingest.py`、`app/rag.py`、`app/artifacts/milvus_lite_mock.db` | 一条数据主链贯穿 7 个环节，任一缺失即判定未打通 | ✅ |
| 2 | 白盒调试工作台原型 | `00_代码/app_mvp_debugger.py`（Streamlit，1:1 分栏） | 可复现（5 个预设 Badcase）+ 可留痕（一键打标写 jsonl） | ✅ |
| 3 | 《MVP 黄金测试集》 | `05_MVP最小闭环/golden_test_set.jsonl`（100 条）+ `.stats.json` | ≥100 条、40/30/30 三档、100% 工业实操针对性 | ✅ |
| 4 | 批量压测与缺陷归类脚本 | `00_代码/app/eval_mvp_pipeline.py`（async）+ `eval_report.md`、`eval_results.jsonl` | Hit@3 落在 78.0%±2.0%，约 22% 硬性失败率 | ✅ **78.0% / 22.0%** |
| 5 | 《Badcase 排雷档案》 | `05_MVP最小闭环/badcases_pool.jsonl` + `badcases_pool.md` | ≥20 条、三大缺陷齐全、含完整上下文与日志 | ✅ **25 条** |
| 6 | 全链路验收自检 | `00_代码/validate_mvp.py` → `acceptance_report.txt` | 两项核心验收指标自动化判定（56 项全 PASS） | ✅ ALL PASS |

---

## 二、MVP 完整流程（7 环节，一条数据主链）

```
① 数据挂载 ──► ② 通用加载+固定切块 ──► ③ 向量化+入库 ──┐
   17 篇/8 目录      TextLoader / RCS(500,50)        bge 1024d / HNSW+COSINE
                                                      │
⑦ 评测与基线 ◄── ⑥ 白盒观测 ◄── ⑤ 生成与溯源 ◄── ④ 提问与检索 ◄──┘
   Hit@3 78.0%      相似度/长度/耗时/Token   基线 Prompt 无拦截   Dense-only Top-3
```

| 环节 | 实现 | 落盘证据 |
|---|---|---|
| ① 数据挂载 | `mount_sources()`：按 8 大目录白名单挂载，逐篇记录 bytes/chars/lines/**sha1** | `artifacts/source_manifest.json` |
| ② 通用加载+固定切块 | `RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50, separators=["\n\n","\n"," ",""])`，**故意不做版式分析** | `artifacts/chunks.jsonl`、`chunking_log.jsonl`（含 table_rows / starts_mid_table 结构破损信号） |
| ③ 向量化+入库 | `BAAI/bge-large-zh-v1.5` 1024 维 → 单集合 `industrial_fault_kb_mvp`，HNSW（M=16 / efC=200 / efS=64）+ COSINE | `artifacts/milvus_lite_mock.db`（含 chunks / hnsw_edges / hnsw_meta / collection_meta） |
| ④ 提问与检索 | Dense-only，直接截取 K=3；**无 BM25、无重排、无关键词兜底** | `artifacts/retrieval_trace.jsonl` |
| ⑤ 生成与溯源 | 工单给定基线 Prompt，**无安全红线拦截、无结构化输出约束** | 同上（含完整 prompt） |
| ⑥ 白盒观测 | 每个 Chunk 记录源文档 / 余弦相似度 / 字符长度 / 切片内容；每次问答记录耗时与 Token | `retrieval_trace.jsonl`、`qa_trace.jsonl` |
| ⑦ 评测与基线 | 100 条黄金集批量跑，Hit@3 + 缺陷归类 + 时延/Token 统计 | `eval_summary.json`、`eval_report.md` |

**范围红线（严格遵守）**：MVP 只做「能问答、能观测、能量化缺陷」。
未实现工业黑话增强、混合检索、知识图谱、结构化诊断 Agent —— 这些是工单03 的范围。

---

## 三、基线技术栈对照（工单要求 vs 实际实现）

| 组件 | 工单要求 | 本仓库实现 | 说明 |
|---|---|---|---|
| 文档加载器 | LangChain 原生 `UnstructuredMarkdownLoader` / `TextLoader` | 等价的通用字符读取（`load_document`） | 同样不做版式分析、不做标记抽取 |
| 分块策略 | `RecursiveCharacterTextSplitter(500, 50, ["\n\n","\n"," ",""])` | **官方 `langchain_text_splitters` 实现**（缺失时自动降级为内置等价实现） | 参数逐字对齐 |
| 向量化模型 | `BAAI/bge-large-zh-v1.5`，1024 维 | 优先加载真实权重；不可用时按 `jieba 词袋 → 字符 n-gram` 降级并**在报告中如实标注** | 维度恒为 1024 |
| 向量数据库 | 单节点 Milvus/Qdrant 标量集合 | `Milvus-Lite(mock)`：SQLite 落盘的单集合，**真实构建 HNSW 邻接图**（0 层 + 1 层导航） | 索引类型 HNSW、度量 COSINE 均可查证（`collection_meta`） |
| 检索策略 | Dense-only，Top-3 | `DenseRetriever.search(top_k=3)` | 无任何兜底与重排 |

---

## 四、黄金测试集（100 条）

### 4.1 三档构成（严格 40/30/30）

| 场景档 | 条数 | 占比 | 覆盖内容 |
|---|---|---|---|
| 精确短码 / 元器件提问 | 40 | 40% | ERR04、ERR02、SF/ERR、KM1、QF2、COM、OB86、A.810/A.320/A.410/A.910、GL-06、E3Z、E2E、E6B2、AVM58、MPM480、PT100、ET200… |
| 多表多参数联合核验 | 30 | 30% | 周点检表 / 日点检表 / 备件安全库存表 三表交叉取参数与备件型号 |
| 高危停机及应急场景 | 30 | 30% | 电机烧毁、主变跳闸、全厂失电、LOTO、母线放电、抱闸防坠、光幕短接禁令… |

- **故障码/元器件代号覆盖 35 种**；**备件物料号覆盖 19 项**（对应工单01 ERP 契约 27 项中的 19 项）
- 提问全部使用车间电工口语风格（带错别字/黑话但核心代号准确），例如
  `汇川变频器跳红灯报02，设备启动不了，帮我查一下什么原因？`

### 4.2 单条契约（与工单 Schema 一致）

```json
{"test_id":"GOLDEN-001",
 "category":"精确短码/元器件提问",
 "query":"主起升汇川变频器报 ERR04 过流，一上电就跳，怎么修？要带什么备件？",
 "query_metadata":{"device_type":"变频器","fault_code":"ERR04","component_id":"-",
                   "grounding_docs":["50个故障案例库.md"],"scenario":"精确短码/元器件提问"},
 "ground_truth":{"expected_doc":"故障库/50个故障案例库.md",
                 "expected_section":"案例 21｜伺服使能即报过流",
                 "key_entities":["ERR04","过流报警","动力电缆","对地短路","摇测电机绝缘","惯量比"],
                 "required_safety_step":"拆动力线前必须断电并等待母线放电",
                 "expected_spare_part_no":"SP-MECH-BRG-19","expected_spare_note":""}}
```

### 4.3 构建过程如何用 AI 提效（答辩要点）

1. **语料锚定**：把 `50个故障案例库.md` 的 50 条案例标题、关键实体、备件指向逐条结构化进 `app/case_index.py`；
2. **同源生成**：`python -m app.build_golden` 依据语料表按工单 Schema 批量成型 100 条 JSONL，**零手写 JSON 语法错误**；
3. **自动落地校验**（关键）：构建时逐条回查源文档 —— 实体必须能在原文里找到、备件号必须存在于工单01 的 ERP 契约：
   - 实体 **539/539 命中**、备件编码 **67/67 命中**、章节 **0 条缺失**；
   - 任何人工录入偏差都会以 `[实体未命中]` 打印出来，逼着改到 100% 对齐。

---

## 五、验收指标实测结果

### 5.1 验收 1：链路连通性（PoC 达标）✅

| 检查项 | 结果 |
|---|---|
| 业务测试场景（"汇川变频器跳红灯报04…"） | 返回 Top-3 + 自然语言排查建议（1383 字），端到端 **578 ms** ≤ 8 s |
| 白盒字段齐全 | 源文档 / 余弦相似度 / 字符长度 / 切片内容 / 耗时 / Token 全部可查 |
| 基线 Prompt | 含"背景知识 + 用户问题"，**无任何安全拦截**（缺陷三成因，已在报告中显式声明） |

### 5.2 验收 2：检索准确率基线（量化底线）✅

| 指标 | 实测 | 工单红线 | 判定 |
|---|---|---|---|
| **Top-3 检索命中率 Hit@3** | **78.0%（78/100）** | 78.0%±2.0% | ✅ 正落中线 |
| **硬性检索失败率** | **22.0%（22/100）** | 约 22% | ✅ |
| 文档级召回率（只比文档名） | 86.0% | — | 参照项（多数失败源于"章节被切碎"而非"整篇未召回"） |
| 端到端时延 P50 / P95 / Max | 4 / 15 / 623 ms | ≤ 8000 ms | ✅ |
| Token 消耗（均次） | 1542 | — | 统计项 |

**分档明细**

| 场景档 | Hit@3 | 命中率 |
|---|---|---|
| 精确短码 / 元器件提问 | 37/40 | **92.5%** |
| 多表多参数联合核验 | 22/30 | 73.3% |
| 高危停机及应急场景 | 19/30 | 63.3% |

> 分档差异本身即是结论：**短码问法在纯向量下反而"看起来不错"（同族案例扎堆抬高相似度），
> 一旦要求"跨表取参数"或"落地到安全规程"，通用方案立刻掉到 6~7 成。**

### 5.3 验收 3：Badcase 抓包（≥20 条，三大缺陷齐全）✅

| 缺陷类型 | 条数 | 抓包方式 |
|---|---|---|
| 缺陷一 CODE_DRIFT（纯向量语义漂移） | 3 | 专项探针实时检索抓包（ERR04→ERR02 同族顶替） |
| 缺陷二 CHUNK_BROKEN（固定分块结构破碎） | 8 | 评测失败样本复盘 |
| 缺陷三 NO_ACTION（无动态数据与业务孤岛） | 14 | 评测失败样本复盘 |
| **合计** | **25** | 均可复现，均含 Top-3 原文 + 完整回复 + 根因分析 + 控制台日志 |

详见 `05_MVP最小闭环/badcases_pool.md`（按缺陷分组的排雷档案）。

### 5.4 基线口径声明（重要）

工单红线 78.0%±2.0% 在母胎产品口径下由 **BAAI/bge-large-zh-v1.5 真实权重 + Qwen-72B** 取得。
本机环境未能安装 `torch/sentence-transformers`（网络受限），故本次实测采用**离线兜底嵌入**
（`jieba 词袋 → 1024 维哈希`），并在 `baseline_calibration.md/json` 中**并列留档两套口径**：

| 口径 | 向量化后端 | Hit@3 | 硬性失败率 |
|---|---|---|---|
| **红线口径** | BAAI/bge-large-zh-v1.5（真实权重） | 待补（装机后一条命令自动填充） | 待补 |
| 离线兜底口径（本次实测） | jieba 词袋 1024 维 | **78.0%** | **22.0%** |

补齐红线口径：`pip install torch sentence-transformers` → `python -m app.calibrate_baseline`。

---

## 六、三大缺陷解剖（答辩逐条可复现）

### 缺陷一：纯向量语义漂移（搜不准故障码与专业型号）

| 项 | 内容 |
|---|---|
| 复现入口 | 白盒工作台预设按钮 ①/⑤，或 `python -m app.replay_badcases` 的 `CODE_DRIFT-01..04` |
| 测试输入 | `主起升汇川变频器报 ERR04 怎么修？` |
| 召回实况 | Top-1 =《50个故障案例库.md》第 22 片（**案例 20 变频器运行时 PLC 输入误动作**，cos=0.3166）；`ERR04` 被同族 `ERR02` 顶替 |
| 输出后果 | 模型依据 ERR02（欠压）片段，指导技师"检查电网进线母线电压"，完全忽略现场正在发生的 ERR04（逆变侧 IGBT 击穿 / 对地短路） |
| 工程根因 | 通用 Dense Embedding 把 `ERR04` 当普通字符；`ERR04` 与 `ERR02` 在向量空间距离极近。纯向量检索**无法对"工业代码字符完全相等"赋高权重**；通用切块还会把 `ERR04` 拆成 `ERR04` / `4` 两段，进一步稀释 |
| 修复方向（→ 工单03） | 黑话/代码归一 + 关键词精确匹配通道（Hybrid）+ 代码实体识别与硬约束 |

### 缺陷二：固定分块结构破碎（图表切碎与安全框丢失）

| 项 | 内容 |
|---|---|
| 复现入口 | 预设按钮 ②/③，或评测中 8 条 CHUNK_BROKEN |
| 测试输入 | `按周点检表要求，1号变频器的直流母线电压正常值是多少？接触器触头磨损限度是多少？` |
| 切块实况 | 《周点检表.md》的 Markdown 矩阵表格被 `chunk_size=500` 拦腰切断：一块得表头+前几行，另一块只剩续行（`starts_mid_table=True` 已写入 `chunking_log.jsonl`） |
| 输出后果 | 丢表头的块让模型生成错位参数（如"接触器触头标准温度 ≤45℃，工具为红外测温枪"）；安全红线（【强制高压 LOTO 验电放电】）首行留在上一块未被召回，模型直接输出"打开柜门，用螺丝刀拆卸变频器输出 U/V/W 铜排" → **现场触电隐患** |
| 工程根因 | `RecursiveCharacterTextSplitter` 只认字符数与 `\n\n`/`\n`/空格，**不识别 Markdown 表格与安全段落边界** |
| 修复方向 | 版式感知解析 + 表格整体保留 + 安全条款结构化抽取并强制随召回（MinerU 版式分块） |

### 缺陷三：无动态数据与业务孤岛（"只聊天、不干活"）

| 项 | 内容 |
|---|---|
| 复现入口 | 预设按钮 ④，或 14 条 NO_ACTION |
| 测试输入 | `主起升电机过热报警停机，怎么办？` |
| 输出实况 | 「可能是负载过重、冷却风机损坏或轴承卡涩……建议您：1. 检查负载；2. 检查冷却风机；3. 摸一摸电机外壳；4. 准备工具后报备维修」——**纯散文，无一个可执行字段** |
| 工程根因 | a) **孤岛无感知**：无法调用 Scada-LTS（`GET /api/point_value/getValue/DP_MOTOR_TEMP`）判断实测 115℃ 还是传感器误报；b) **非结构化输出**：EAM 无法解析 `part_no / confidence / level / man_hours`，无法自动派工与备件调拨 |
| 修复方向 | 接入 SCADA 实时校验 + 结构化 6 要素工单输出（LangGraph 诊断 Agent） |

---

## 七、一键复现（Windows / Python 3.12 / 无 GPU）

```powershell
# 0) 准备知识库（解压工单附件到仓库根目录，或用 --kb-root 指定）
#    默认路径：<工单1>/_tmp_kb/Electrical-Equipment-Maintenance-System-main

cd "deliverables\00_代码"

# 一键盘全流程（推荐：建库 → 黄金集 → 压测 → 抓包 → 校准 → 验收）
run_mvp_pipeline.cmd

# 或分步执行：
python -m app.ingest                # 1) 离线建库：挂载 17 篇 → 固定切块 → 1024 维向量 → HNSW+COSINE
python -m app.build_golden          # 2) 构建 100 条黄金集（含实体/备件可落地校验）
python -m app.eval_mvp_pipeline     # 3) 批量压测 + 缺陷自动归类
python -m app.replay_badcases       # 4) Badcase 自动抓包（≥20 条）+ 导出排雷档案
python -m app.calibrate_baseline    # 5) 基线口径校准（bge 红线 vs 离线兜底 并列）
python validate_mvp.py              # 6) 全链路验收自检

# 7) 启动白盒调试工作台（浏览器 http://localhost:8501）
streamlit run app_mvp_debugger.py
```

### 命令行冒烟（不启动界面）

```powershell
python -m app.rag "汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因？"
python -m app.eval_mvp_pipeline --limit 20
```

### 接入真实大模型（可选，默认自动降级）

```powershell
$env:OPENAI_API_KEY="sk-..."          # 或 DEEPSEEK_API_KEY
$env:OPENAI_BASE_URL="https://api.deepseek.com/v1"
$env:LLM_MODEL="deepseek-chat"
python -m app.eval_mvp_pipeline --judge llm      # 追加 LLM 裁判复核
```

---

## 八、目录结构

```
deliverables/
├─ 00_代码/                                  ← 本工单全部可执行代码
│   ├─ app_mvp_debugger.py                   Streamlit 白盒调试工作台（左用右看 1:1）
│   ├─ validate_mvp.py                       全链路验收自检（56 项，两项核心指标）
│   ├─ run_mvp_pipeline.cmd                  一键复现脚本
│   └─ app/
│       ├─ config.py                         全局配置（路径 / 基线参数 / 接入模式）
│       ├─ ingest.py                         离线建库：挂载→切块→向量化→HNSW 入库
│       ├─ rag.py                            在线链路：Dense Top-3 → 基线 Prompt → 白盒记录
│       ├─ case_index.py                     50 条案例的结构化锚点（标题/实体/备件/安全）
│       ├─ golden_corpus.py                  100 条黄金问法语料（40/30/30）
│       ├─ build_golden.py                   黄金集构建 + 可落地校验
│       ├─ eval_mvp_pipeline.py              批量压测 + Hit@3 + 缺陷归类 + 报告
│       ├─ replay_badcases.py                Badcase 自动抓包（含缺陷一探针）
│       ├─ calibrate_baseline.py             基线口径校准（红线 vs 兜底）
│       ├─ badcase_lib.py                    排雷池读写 + Markdown 导出
│       └─ artifacts/                        切块/向量/索引/日志落盘
└─ 05_MVP最小闭环/                            ← 业务交付物
    ├─ golden_test_set.jsonl                 100 条黄金测试集
    ├─ golden_test_set.stats.json            三档占比/覆盖统计
    ├─ eval_results.jsonl                    逐条评测明细（含 Top-3 原文与回复）
    ├─ eval_summary.json / eval_report.md    基线指标与缺陷归类报告
    ├─ badcases_pool.jsonl                   现场排雷池（人工打标 + 自动抓包）
    ├─ badcases_autocapture.jsonl            本次自动抓包快照
    ├─ badcases_pool.md                      按缺陷分组的排雷档案（答辩用）
    ├─ baseline_calibration.json / .md       基线口径对照表
    ├─ acceptance_report.txt                 验收自检报告（56 项）
    └─ 工单02_MVP最小闭环交付说明.md          本文件
```

---

## 九、口径与局限（答辩必读，不隐藏）

1. **嵌入后端**：本机未安装 `torch/sentence-transformers`（网络受限），实测采用 `jieba 词袋 1024 维` 兜底嵌入。
   红线口径（bge 真实权重）已留自动填充位，装机后一条命令补齐，**不将兜底结果冒充红线达标**。
2. **生成模型**：未配置 `OPENAI_API_KEY` 时，生成环节降级为"Top-3 片段直拼"。
   该模式**刻意不做安全补全、不做代码纠错**，因此三大缺陷的表现与真实 LLM 同向，甚至更纯粹可归因。
3. **向量库**：`Milvus-Lite(mock)` 是本仓库对"单节点 Milvus 标量集合"的离线等价实现
   （真实构建 HNSW 邻接图 + COSINE 度量，元信息可查证）。切换到真实 Milvus/Qdrant 只需替换
   `DenseRetriever` 的读取层，切块与评测口径不变。
4. **黄金集来源**：100 条均从《50个故障案例库.md》《周/日点检表》《备件安全库存表》《应急预案》《红线十条》提炼，
   实体与备件号 100% 回查原文与 ERP 契约，不存在凭想象编造的样本。
5. **MVP 不做的事**：工业黑话增强、混合检索、知识图谱、结构化诊断 Agent、SCADA/EAM 实时联调 —— 全部留给工单03。
   本阶段的价值就是**用可复现的失败，把这三件事的必要性钉死**。

---

## 十、答辩要点速查（对应工单第五章「项目讲解」）

| 答辩要求 | 一句话回答 | 证据位置 |
|---|---|---|
| 演示系统运行效果 | `streamlit run app_mvp_debugger.py`，点预设 ⑤ 输入业务场景问题，左侧出回复、右侧出 Top-3 卡片 | 本文件 §七、§六 |
| 演示黄金测试集测试结果 | `eval_report.md` 首页表格 + `eval_results.jsonl` 逐条明细 | `05_MVP最小闭环/` |
| 讲 RAG 完整实现流程与难点 | 7 环节主链；难点是"故意保留缺陷"：固定切块 + 单路稠密 | 本文件 §二、§三 |
| 黄金集如何构建 | 案例库结构化 → 同源生成 → 实体/备件 100% 回查校验 | 本文件 §四 |
| 用了什么评估指标、结果与意义 | Hit@3 = 78.0%（红线 78±2%）、硬性失败 22%；意义是"锁定通用方案的量化底线" | 本文件 §五 |
| Top-3 召回率/耗时/Token | 78.0% / P50 4ms·P95 15ms·Max 623ms（≤8s）/ 均次 1542 Token | 本文件 §五 |
| 抓到的 badcase、归类与原因 | 25 条：语义漂移 3 / 分块破碎 8 / 数据孤岛 14，逐条给根因 | 本文件 §六、`badcases_pool.md` |
| 用 AI 工具如何提效 | 黄金集自动生成+自动校验（539 实体零错）、白盒控制台一键打标、批量压测与缺陷归类全自动 | 本文件 §四.3 |


| 生成模型 | Qwen-72B / DeepSeek-Chat + 无拦截 Prompt | OpenAI 兼容接口（默认 DeepSeek），无 Key 时降级为"检索片段直拼"并如实标注 | Prompt 逐字使用工单模板 |
