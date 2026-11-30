# 工单03-1 研发模块说明

> 本目录包含 5 个核心类模块，覆盖「解析→识别→抽取→分块→图谱」全链路。
> **数据来源声明**：本演示无真实 GitHub 仓库与真实标注数据，所有文档清单、图纸文本、案例均为 `MOCK` 样本；
> Commit SHA 标记为 `UNKNOWN`。凡无真实数据的字段一律使用 `null` / `UNKNOWN`，禁止编造。

## 一、模块与类职责

| 文件 | 核心类 | 职责 | 对应任务 |
|---|---|---|---|
| `document_parser.py` | `DocumentParser` | 8大目录资产盘点、来源哈希、异步并发解析、超时重试、分层存储 | 任务1 |
| `multimodal_recognizer.py` | `MultiModalRecognizer` | 电气符号/连接关系识别、跨页表格表头重建、LOTO区域标记、图纸摘要 | 任务2 |
| `knowledge_extractor.py` | `KnowledgeExtractor` | 14字段Schema抽取、Pandas+正则清洗对照、needs_review队列 | 任务3 |
| `semantic_chunker.py` | `SemanticChunker` | 语义锚点分块、表格/安全框保全、Parent-Child、Hit@3、幂等写入 | 任务4 |
| `knowledge_graph_builder.py` | `KnowledgeGraphBuilder` | 五元组抽取、MERGE Cypher、去重校验、查询案例 | 任务5 |

## 二、关键设计落点

- **跨页表格表头完整**：`SemanticChunker.split_by_anchor` 为每个表格块附加 `表头：...` 前缀，
  并标记 `header_inherited=true`；`MultiModalRecognizer.rebuild_cross_page_table` 在后续页缺失表头时继承首页表头。
- **LOTO 安全框不被切开**：`split_by_anchor` 将含 `【LOTO安全警告】/警告/必须断电` 的段落判为独立安全块，
  不与维修步骤同块；`_protect_loto` 检查标记成对性，不成对则标记复核。
- **Parent-Child**：`build_parent_child` 将同锚点 Child 合并为 Parent，Child 用于精确召回、Parent 用于上下文补全。
- **幂等写入**：`dedup_and_write` 以 `ChunkID + version` 为键去重。
- **异步加速比**：`parse_batch` 在同一进程内实测串行与并发耗时，计算加速比，非预置数字。

## 三、运行方式

```bash
cd 02_研发
python document_parser.py          # 输出盘点/加速比统计，生成 parse_errors.jsonl
python multimodal_recognizer.py    # 输出图纸摘要
python knowledge_extractor.py      # 输出14字段抽取与清洗对照
python semantic_chunker.py         # 输出三方案 Hit@3 与幂等写入统计
python knowledge_graph_builder.py  # 输出五元组去重与 Cypher 预览
```

## 四、依赖

- 必需：Python 3.10+（标准库 `asyncio` / `concurrent.futures` / `re` / `hashlib`）。
- 可选：`pandas`（用于向量化清洗）。**未安装时自动降级为等价纯 Python 清洗**，功能与对照记录不受影响。
- 生产扩展：将 `_mock_parse` 替换为 MinerU SDK，`store` 替换为 pymysql / pymongo / redis-py，
  `vector_store` 替换为 Milvus / Qdrant，`build_cypher` 输出导入 Neo4j。

## 五、真实产物

| 文件 | 来源 |
|---|---|
| `parse_errors.jsonl` | `DocumentParser.run()` 真实运行生成（含文件名/错误类型/重试次数/时间） |
| `chunks_sample.json` | `SemanticChunker` 真实切块输出（含 Parent-Child 与三方案 Hit@3） |
| `cypher_sample.cypher` | `KnowledgeGraphBuilder.run()` 真实生成的 MERGE 语句 |
