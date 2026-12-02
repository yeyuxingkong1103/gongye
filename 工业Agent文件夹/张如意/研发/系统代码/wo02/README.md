# 工单02 · MVP最小闭环与白盒工作台

**一句话能力**：固定切块（500/50）+ **bge-large-zh-v1.5（1024 维）** + **Milvus Lite 持久化向量库（HNSW/COSINE）** + Dense-only Top-3，100 条黄金集、Streamlit 白盒工作台、真实 DeepSeek 调用与 30 例三类缺陷解剖。

**测试**：13 passed ｜ **正式栈 Hit@3 = 0.78（78/100，母胎 78.0%±2.0% 区间内）** ｜ 严格内容级 0.61 ｜ 硬性失败 22%

## 正式栈（2026-12-01 实测，不是降级模拟）

| 组件 | 实现 | 证据 |
|---|---|---|
| Embedding | **bge-large-zh-v1.5**，1024 维，本地 `D:/zg6/bge-large-zh-v1.5`；`pytorch_model.bin` 1.24GB，SHA256=`bf84a56f...a207f2` 与 ModelScope LFS 一致 | `data/artifacts/wo02_official_run.json` |
| 向量库 | **Milvus Lite**（Milvus 官方嵌入式），落盘 `C:\Users\xiaoyi\.wo02_vectordb\wo02_milvus.db`；集合 `wo02_chunks`，147 块 | `data/vectordb/wo02_milvus_meta.json` |
| 索引/度量 | **HNSW**（M=16, efConstruction=200）/ **COSINE** | 同上 + `describe_index` 实测 |
| 检索 | Dense-only Top-3（工单02 范围，不引入混合检索/图谱） | `wo02/src/mvp_rag/official.py` |
| LLM | **DeepSeek 真实调用**：`deepseek-flash`，输入 29 / 输出 512 tokens，4909ms | `data/artifacts/wo02_llm_real_call.json` |
| 本机运行 | Streamlit 真实启动，`/_stcore/health` = ok；真实问答截图 | `wo02/docs/白盒工作台-正式栈截图-标注.png` |

**正式评测指标**（100 条黄金集，`wo02/src/eval_official.py`）：

| 指标 | 实测 | 说明 |
|---|---|---|
| Hit@3 | **0.78（78/100）** | Top-3 命中 expected_doc（docs 级 Recall@3） |
| 严格内容级 | 0.61（61/100） | 同块正文含 expected_section/key_entity |
| 硬性失败率 | **22%（22/100）** | 与工单“约 22% 失败率”一致 |
| 短码 / 多表 / 高危 | 1.00 / 0.7667 / 0.50 | 短码 40/40（严格 37/40）；多表 23/30；高危 15/30 |
| 时延 | p50 **56.39ms** / p95 **76.95ms**（多次复测 15.6~59.2ms，CPU 波动） | 2026-12-02 复用索引复测；bge 编码 + Milvus HNSW 检索 |
| 建库 | 本次复用索引 load 23.14s / embed 0（多次复测 8.9~23.1s）；首次建库 15.3s / 6.2s | 147 chunks，CPU |

> 说明：旧标注集 hash/内存基线为 Hit@3 0.77（77/100，严格 0.64）；2026-12-02 短码题修正后，新黄金集的 hash 对照为 0.76（76/100，严格 0.63），正式栈为 0.78（78/100，严格 0.61）。差异来自向量后端/向量库，而非改标注。短码类 40 条中已把 ERR02/ERR04/KM1/QF2/BF红灯 五个真实短码写入 query；Hit@3 保持 40/40，严格 37/40，暴露语义漂移。

## LLM 裁判（可选，PDF F7）

2026-12-02 实测 `python wo02/src/eval_llm_judge.py --concurrency 8`（DeepSeek deepseek-flash）：**100/100 判完、0 错误**；LLM 语义 Hit@3 **58/100（0.58）**；缺陷 CODE_DRIFT 1 / CHUNK_BROKEN 27 / NO_ACTION 14；与确定性 doc 级 Hit@3 一致率 **80/100**；Token 117,114，wall 19.66s。LLM 裁判按“Top-3 是否含期望章节核心内容”判定，接近严格内容级 0.61；**主指标仍为确定性 doc 级 0.78**，LLM 结果单独归档 `data/artifacts/wo02_llm_judge.json`，不混入基线。

## 强制交付物（按 PDF 验收表）

| # | 交付物 | 路径 | 要点 |
|---|---|---|---|
| 1 | MVP 最小运行闭环原型 | `wo02/src/mvp_rag/{pipeline,official,vector_store}.py`、`app_mvp_debugger.py` | 正式栈 bge+Milvus；5 个预设 Badcase；一键打标；真实运行截图 |
| 2 | 黄金测试集 | `data/golden_qa_v1.jsonl` | 100 条（40/30/30）；高危 30 条证据章节逐条核对修正；ground_truth 含 `expected_spare_part_no`（29 条有备件型号/订货号，其余按“若有”留空） |
| 3 | 异步压测脚本与原始日志 | `scripts/eval_pipeline.py`、`wo02/src/eval_official.py` | hash 快速版 100 条原始日志 + bge/Milvus 正式版逐条记录 |
| 4 | 缺陷解剖报告 | `wo02/docs/WO-002-REPORT.pdf`、`.xlsx` | 真实运行截图 + 缺陷量化 + 02→03 改造映射 |

## 运行命令

```bash
# 正式栈评测（bge-large + Milvus HNSW）
WO02_BGE_MODEL=D:/zg6/bge-large-zh-v1.5 python wo02/src/eval_official.py

# 白盒工作台（自动优先正式栈；已设置 DEEPSEEK_API_KEY 时默认真实 LLM）
streamlit run app_mvp_debugger.py --server.port 8501

# 快速 hash 基线（测试/对比用，不加载大模型）
python scripts/eval_pipeline.py --concurrency 8
```

## 降级/边界说明（如实）

- ⚠️ **Milvus Lite 是官方嵌入式版本，不是独立 Milvus/Qdrant 集群**；HNSW/COSINE 已实测，但没有多节点/服务端并发能力。
- ⚠️ **Milvus Lite 在 Windows 中文路径下无法持久化 HNSW 索引**（faiss 写索引失败）；向量库改落 ASCII 用户目录 `%USERPROFILE%\.wo02_vectordb\`，可用 `WO02_VECTOR_DB_PATH` 覆盖；项目内仅保留 meta 与哈希。
- ⚠️ **默认批量指标不调用 LLM**：100 条主指标衡量检索，生成阶段用确定性离线回答；另提供可选 `wo02/src/eval_llm_judge.py`（100 条 LLM 裁判已跑通并单独留证，不混入 0.78 主指标）。真实 LLM 生成仅用于工作台演示，已单独留证。
- ⚠️ 母胎短码 ERR04/KM1/QF2/BF 教学库计数为 0，相关 Badcase 标 MOCK 扩展。
- ⚠️ 严格内容级 0.61、短码类严格 37/40、高危类 Hit@3 0.50：固定切块仍会切碎表格/LOTO，这是 03-1 锚点切块要解决的问题。
- ⚠️ bge-large 权重 1.24GB 不入 Git（`.gitignore` 排除模型权重）；本机路径与 SHA256 已记录，可用 ModelScope 重新下载。

详见 `docs/01-设计与实现.md`、`docs/02-测试结果.md`、`data/artifacts/wo02_eval_official.json`、`data/artifacts/wo02_official_run.json`。
