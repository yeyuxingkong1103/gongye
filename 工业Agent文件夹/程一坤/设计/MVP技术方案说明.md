# MVP 技术方案说明（设计）

> 归属项目：工业设备故障智能诊断与工单管理 Agent（一个项目，端到端流水线）
> 本文档承接《系统业务流程图与Agent架构技术规格书(PRD)》，落定 MVP 阶段的最小闭环设计与基线口径。

## 一、MVP 定位与范围红线

- **做什么**：能问答、能观测、能量化缺陷——把挂载的 8 大目录 17+ 份 Markdown 资产建成纯向量知识库，跑通"离线建库 + 在线问答评测"双链路，锁定 78%±2% 的纯向量检索基线，抓包 ≥20 个 Badcase。
- **不做什么**（后续优化阶段才做）：工业黑话增强、混合检索、知识图谱、结构化诊断 Agent、SCADA/ERP/EAM 工具调用。**故意保留通用方案缺陷**作为后续对照基线。

## 二、双链路架构

```
【离线建库】
KB_ROOT(_kb/…17+ md) ──通用加载──> 固定切块(500/50, Recursive 等价实现)
   ──bge 向量化(1024维目标/512维降级)──> 余弦索引落盘(研发/mvp_index/)

【在线问答评测】
Query(自然语言/ERR04/KM1 短码) ──Dense-only Top-3──> 简单Prompt拼接
   ──LLM生成/抽取式兜底──> 回答+溯源 ──白盒观测(Chunks/分数/耗时/Token)──>
   Golden Test Set 批量评测(Hit@3) ──Badcase 留痕(badcases_pool.jsonl)
```

## 三、基线技术栈（方案指定，严禁升级）

| 环节 | 指定口径 | 本实现 | 备注 |
|---|---|---|---|
| 文档加载器 | 通用字符读取器，无版面分析 | `mvp_ingest.load_markdown_files` | 保留表格切碎缺陷 |
| 分块策略 | RecursiveCharacterTextSplitter(500/50) | `mvp_ingest.fixed_split` 最小等价实现 | 缺陷二复现点 |
| 嵌入模型 | BAAI/bge-large-zh-v1.5（1024 维） | 三级降级：bge-large → bge-small(缓存) → n-gram 哈希 | 实测口径自动写入 index.meta.json |
| 向量库 | 单节点 Milvus/Qdrant，HNSW+Cosine | numpy 平面余弦索引（MVP）；生产口径换 HNSW | 225 Chunks 规模下精度等价 |
| 检索策略 | Dense-only Top-3 | `mvp_retriever.search` | 缺陷一复现点 |
| 生成模型 | Qwen-72B/DeepSeek-Chat + 简单 Prompt | OpenAI 兼容接口（环境变量注入），未配置走抽取式兜底 | 无安全红线拦截=缺陷三复现点 |

## 四、黄金测试集设计（100 条）

| 维度 | 条数 | 来源 | ground truth 锚定方式 |
|---|---|---|---|
| 精确短码/元器件提问 | 50（50%≥40% 要求） | 50 个故障案例库逐案例口语化+工业代码 | expected_chapter=案例号（100% 可验证） |
| 多表多参数联合核验 | 25 | 日/周点检表、备件表、票样、台账、MTTR 口径 | target_entities=阈值/编码实体 |
| 高危停机及应急场景 | 25 | 红线十条、应急预案、演练方案与复盘样例 | 同上 |

每条样本 100% 通过 expected_doc 仓库存在性校验（生成器内置，防幻觉 ground truth）。

## 五、评测与缺陷归类口径

- **Hit@3**：Top-3 中存在 Chunk 满足"来自 expected_doc 且（案例号锚点命中 或 ≥1 关键实体命中）"；
- **三大缺陷归类**：
  - CODE_DRIFT：召回了其他案例（短字符语义漂移，如 ERR02↔ERR04）；
  - CHUNK_BROKEN：正确文档已召回但章节/实体缺失（表格切断/安全警告脱落）；
  - NO_ACTION：Top-3 与目标完全无关（"只聊天不干活"的知识侧表现）；
- **留痕**：评测未命中样本与工作台手工打标共用 `测试/badcases_pool.jsonl`（同一 JSON 格式），后续优化阶段修复前后用同一池对比。

## 六、文件清单（本项目内）

| 文件 | 归属目录 | 职责 |
|---|---|---|
| mvp_config.py | 研发/ | 全局口径（路径/分块/模型/Prompt/缺陷枚举） |
| mvp_ingest.py | 研发/ | 离线建库（挂载→切块→向量化→落盘） |
| mvp_retriever.py | 研发/ | Dense-only Top-3 检索服务 |
| mvp_qa.py | 研发/ | 问答服务（Prompt 拼接+生成+Token 统计） |
| app_mvp_debugger.py | 研发/ | Streamlit 白盒调试工作台 |
| build_golden_testset.py | 测试/ | 黄金测试集生成器 |
| eval_mvp_pipeline.py | 测试/ | 批量压测+Hit@3+缺陷归类 |
| 黄金测试集.jsonl / badcases_pool.jsonl / eval_report.json | 测试/ | 评测资产与留痕 |
| mvp_index/ | 研发/ | 离线建库产物（vectors.npy/chunks.jsonl/index.meta.json） |

## 七、实测基线记录（不写没跑过的数）

以 `测试/eval_report.json` 为唯一事实来源。当前实测（bge 口径，100 条）：Hit@3、分维度命中率、缺陷分布、检索耗时均值/p95 全部落盘。**多表联合与应急场景命中率显著低于短码类**——正是通用方案的硬伤，为后续优化阶段（锚点分块+混合检索+图谱）提供修复靶子。
