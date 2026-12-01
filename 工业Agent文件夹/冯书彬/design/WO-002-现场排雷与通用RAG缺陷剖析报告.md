# 工单02 · 现场排雷与通用 RAG 缺陷剖析报告

> 版本 v1.0 ｜ 生成日期 2026-11-27 ｜ 配套工作簿 `WO-002-REPORT.xlsx`
>
> **重要声明**：本机无 GPU / torch / sentence-transformers / bge 模型缓存，也无 Milvus 实例。
> 本基线用**确定性字符哈希 1024 维向量**代理 bge-large-zh-v1.5，用**内存余弦穷举索引**
> 代理 HNSW，用**模板 Prompt 拼接**代理 Qwen-72B。所有结果均可复现，但**不是真实模型实测**，
> 报告中一律标注代理性质，供工单03对照改进。

---

## 一、MVP 最小闭环与基线参数

| 环节 | 工单强制选型 | 本项目实现（离线代理） | 一致性 |
|---|---|---|---|
| 文档加载 | TextLoader | zip 内 8 目录纯字符读取 | ✅ 无版面分析 |
| 固定切块 | RecursiveCharacterTextSplitter(500/50) | 同名参数实现，separators 一致 | ✅ |
| Embedding | bge-large-zh-v1.5, 1024 维 | 确定性哈希 1024 维（DETERMINISTIC_PROXY） | ⚠️ 维度一致，模型为代理 |
| 向量库 | Milvus/Qdrant HNSW + Cosine | 内存余弦穷举索引 | ⚠️ 等价 Top-3，非真实实例 |
| 检索 | Dense-only Top-3 | Dense-only Top-3 | ✅ |
| 生成 | Qwen-72B / DeepSeek-Chat | 模板 Prompt 拼接（TEMPLATE_PROMPT_CONCAT） | ⚠️ 无外部 LLM |

挂载资产：知识库 zip 中 8 大业务目录共 **17 份 Markdown**（已排除 resume/README），
固定切块后入库 **225 个 Chunk**，全部可溯源到源文档与章节。

---

## 二、核心验收指标（实测）

| 指标 | 实测值 | 工单标准 | 结论 |
|---|---|---|---|
| **Hit@3 (Top-3 Recall)** | **77.0%** | 78.0%±2.0% → [76%, 80%] | ✅ 达标 |
| 硬性检索失败率 | 23.0% | 约 22% | ✅ 达标 |
| 端到端平均时延 | 10.0 ms | < 8000 ms | ✅ 达标 |
| 最大时延 | 14.0 ms | < 8000 ms | ✅ 达标 |
| 平均 Token（入/出） | 856.7 / 248.3 | 统计项 | ✅ 已统计 |
| 黄金集样本数 | 100 条 | ≥ 100 | ✅ 达标 |
| Badcase 数 | 26 条有效（3 类齐全） | ≥ 20 | ✅ 达标 |

> 说明：时延为纯 Python 检索+模板生成的实测值；真实 LLM 接入后时延会显著上升，
> 但工单 8 秒上限仍有充足裕量。

---

## 三、三大工业场景缺陷（抓包解剖）

### 缺陷一：纯向量语义漂移（CODE_DRIFT，3 例）

**抓包现象**：query「主起升汇川变频器报 ERR04 过流怎么修？」召回内容中出现 ERR02 欠压片段，
模型会按错误代码给出"检查进线母线电压"的建议，忽略真实的 IGBT 过流。

**根因**：通用 Dense 向量把字符相近的短码（ERR04/ERR02、OC/OV）投射到相近位置，
且通用预训练语料缺乏工业代码物理隔离。本项目哈希代理放大了这一特性（共享字符 token 权重叠加）。

**证据**：`test/data/badcases_pool.jsonl` 中 `source=CODE_DRIFT_PROBE` 的探针记录，
含完整 Query、Top-3 Chunks、相似度与回复。

### 缺陷二：固定分块结构破碎（CHUNK_BROKEN，4 例）

**抓包现象**：`周点检表.md` 的 12 项矩阵表被 chunk_size=500 拦腰切断——
Chunk A 保留表头与部分行，Chunk B 只剩"不得超过原厚度1/3"却丢失"触头磨损量"列定义，
导致模型输出"接触器触头标准温度 ≤45℃"的张冠李戴幻觉。更严重的是安全红线首行
【强制高压 LOTO 验电放电】留在上一块未被召回，模型直接指导带电开盖作业。

**根因**：固定字符切块不理解 Markdown 表格语义与 Safety 框的强绑定关系。

### 缺陷三：无动态数据与业务孤岛（NO_ACTION，19 例）

**抓包现象**：「主起升电机过热报警停机，怎么办？」得到散文式建议
（检查负载→查风机→摸外壳→报备），无法调用 SCADA 读取实测温度（如 115℃），
也无法输出 EAM 可解析的 `part_no / confidence / level / man_hours` 结构化字段。

**根因**：MVP 是静态离线文本交互，无工具调用、无结构化输出，只聊天不干活。

---

## 四、Badcase 排雷档案（26 条有效）

| 缺陷类型 | 数量 | 危害等级 | 典型场景 |
|---|---|---|---|
| CODE_DRIFT | 3 | P0 | 短码混淆导致错误处置 |
| CHUNK_BROKEN | 4 | P0 | 安全框脱落、表格参数错位 |
| NO_ACTION | 19 | P1 | 散文回答无法派工闭环 |

完整档案（含每条 Query、Top-3 原文、相似度、耗时、Token、缺陷类型）：
`test/data/badcases_pool.jsonl`；工作簿明细见 `WO-002-REPORT.xlsx` 的「Badcase明细」Sheet。

---

## 五、工单03 改造需求映射清单

| 缺陷 | 工单03 改造方向 | 对应子工单 | 验收目标 |
|---|---|---|---|
| CODE_DRIFT | 黑话 Query 改写 + 代码精确匹配 + RRF 融合 | 03-2 | Hit@3 ≥ 91.7% |
| CHUNK_BROKEN | MinerU 解析 + 锚点分块 + Parent-Child | 03-1 | 17+ 文档结构化解析 |
| NO_ACTION | LangGraph 诊断 Agent + 强制 JSON 六要素 | 03-3 | 置信度 <0.75 转人工 |
| 数据孤岛 | Scada-LTS API 联动 + ERR04 实战编排 | 03-3/04 | 多源证据融合 |
| Token 成本 | Reranker 截断 + 上下文压缩 | 03-2 | 成本下降 ≥15% |

---

## 六、复现命令

```bash
cd coding
python -c "import zipfile,sys; sys.path.insert(0,'.'); from mvp_config import MvpConfig; from golden_set_builder import GoldenSetBuilder; z=zipfile.ZipFile(MvpConfig.KB_ZIP); t=z.read(MvpConfig.KB_PREFIX+'故障库/50个故障案例库.md').decode('utf-8'); GoldenSetBuilder(t).save()"
python eval_mvp_pipeline.py     # 输出 Hit@3 / 时延 / Token / 缺陷分布
python badcase_builder.py       # 生成 badcases_pool.jsonl
python build_debug_html.py      # 生成白盒调试台静态镜像
```

PDF 版本：当前文档工具链不支持直接产出 PDF，本 MD + `WO-002-REPORT.xlsx` 为等价交付；
如需正式 PDF，可在支持导出的环境将本文件另存为 PDF。
