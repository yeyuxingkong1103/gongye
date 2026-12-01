# 工单03-1 · 工业多模态知识工程与产业知识资产构建

**一句话能力**：对真实教学库 8 目录 17 份文档做资产盘点与来源哈希溯源，用同一组 50 条真实问题对比固定/锚点/Parent-Child 三种切块的 Hit@3，抽取 228 个实体与 59 条低置信度复核项，并生成设备-故障-根因-措施-备件五元组 Neo4j MERGE Cypher（163 节点 / 161 关系）。

**测试结果**：`9 passed in 7.28s`（`python -m pytest wo03-1/tests -q --basetemp=pytest_tmp/wo03-1`，Python 3.12）

**收益（改前→改后）**：Hit@3 固定切块 **0.72**（36/50）→ 语义锚点 **1.00**（50/50）、Parent-Child **1.00**；LOTO 五步在锚点切块后完整保留（anchor 2 块 / fixed 3 块）。

**降级清单**：
- ⚠️ MinerU / Qwen-VL 未真跑：教学库无图纸/跨页表格源文件，标 MOCK/降级。
- ⚠️ MySQL→SQLite、MongoDB→JSON、Redis→JSON 快照（本机无服务）。
- ⚠️ Milvus/Qdrant→内存索引 + hash 向量（无本地 embedding；Ollama 未运行）。
- ⚠️ Neo4j 未连接：仅生成 Cypher，不声称已导入。
- ⚠️ ERR04/KM1/QF2/IGBT/汇川 教学库计数为 0，母胎设定标 MOCK。
- ⚠️ needs_review 59 条结论为 PENDING_HUMAN_REVIEW，无真实专家签字。
- ✅ 2026-12-01 补强：`manifest.json`（17 文档 + 5 产物 sha256）、`data/snapshots/` 快照与回滚演练（`wo03-1_snapshot_rollback.json`）。
- ⚠️ 异步解析加速比 / Timeout+Retry 未实测；Git 提交/PR/Tag 由总交付统一建立（见根目录过程证据）。

**入口**：`api.py`（META + `/api/wo03-1/{inventory,chunks,compare,graph,analysis}` + `chat_turn`）；实现见 `src/`，产物见 `data/artifacts/`，验收见 `docs/01-设计与实现.md`、`docs/02-测试结果.md`。
