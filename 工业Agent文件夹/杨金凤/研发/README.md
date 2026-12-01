# 研发目录 · 工业设备故障智能诊断与工单管理 Agent

可**端到端运行**的核心系统，覆盖工单02（MVP）、工单03-1~03-4 全部技术能力。默认零外部服务依赖；SCADA/ERP/EAM/LLM 通过可插拔 Provider 接入，默认 MOCK 且显式标注 `data_status="MOCK"`，绝不伪装现场实测数据。

## 模块结构

| 文件 | 对应工单 | 核心能力 |
|---|---|---|
| `industrial_agent/knowledge.py` | 03-1 | 8 大目录资产盘点（带来源哈希）、三类分块（固定/语义锚点/Parent-Child）、50 案例五段式抽取、277 条知识五元组、Neo4j MERGE 语句、parse_errors 异常治理 |
| `industrial_agent/slang.py` | 03-2 | 工业黑话映射（报04→ERR04）、输入注入剥离、异步并发改写、TTL 缓存 |
| `industrial_agent/retrieval.py` | 03-2 | Dense + BM25 双路并发、RRF 融合、Reranker（超时 3s/重试≤2/降级 fallback）、图谱增强、故障码精确保护 |
| `industrial_agent/agent.py` | 03-3 | LangGraph 风格 10 节点状态机、强类型 State、Checkpointer 中断恢复、多源证据融合、置信度加权、LOTO 安全门禁、人工审核 interrupt、6 要素 JSON |
| `industrial_agent/tools.py` | 01/03-3/03-4 | SCADA 测点/告警、ERP 库存/跨仓、EAM 工单、Timeout→Retry→Fallback、权限分级、MCP 工具路由（3 工具 + JSON Schema） |
| `industrial_agent/workorder.py` | 03-4 | 工单六要素生成、幂等主键、状态机（7 态）、审批拦截、S/E/W/L 智能派工、备件缺失预警、数据飞轮复核 |
| `industrial_agent/utils.py` | 03-3/05 | OpenTelemetry 兼容 Trace（trace_id/span_id/duration/tokens）、JSONL 工具 |
| `main.py` | 全工单 | 一键端到端演示入口 |
| `security_eval.py` | 03-3 | 5 条注入攻击专项测试 |
| `configs/agent/agent_config.json` | 03-3 | Agent 配置快照（阈值/步数/三层记忆/门禁） |
| `configs/agent/retrieval_config.json` | 03-2 | 检索配置快照（RRF/Reranker/缓存版本号） |
| `configs/agent/diagnosis_output_schema.json` | 03-3 | 六要素诊断输出 JSON Schema |
| `configs/agent/prompt_template.json` | 03-3 | 生产 Prompt 模板与 `prompt:` 版本规约 |
| `contracts/tools/mcp_tools.json` | 03-4 | 3 个 MCP 工具的 name/description/inputSchema/requiresApproval 契约 |
| `contracts/tools/tool_selection_accuracy_report.md` | 03-4 | 硬编码 vs MCP 动态路由实测对比报告 |

## 运行

```bash
cd 研发
python main.py build       # 知识工程：解析→分块→抽取→图谱
python main.py diagnose    # ERR04 综合诊断（黑话→检索→SCADA→推理→安全→JSON）
python main.py workorder   # 工单生成→审批→派工→状态流转→飞轮
python main.py mcp         # MCP 工具发现与权限分级
python main.py all         # 全流程一键演示
python security_eval.py    # 注入防护专项
```

## 实测结果

- 资产：17 份文档（8 大目录），50 个故障案例，277 条五元组，590 个 Parent-Child 块，解析异常 0
- ERR04 演示：9 节点执行，置信度 0.407（教学库无 ERR04 精确案例→低置信度转人工，符合"不得把历史案例当真实故障"红线）
- 注入防护：5 条攻击绕过 0 条，成功率 0%
- 工单闭环：备件缺失预警 → 跨仓调拨草稿 → 低权限拦截 → 主管派工 → 6 态流转 → 专家复核入飞轮

## 生产替换点

1. `knowledge.embed()` → `bge-large-zh-v1.5`（1024 维）
2. `retrieval.VectorStore` → Qdrant/Milvus HNSW
3. `retrieval.HybridRetriever._rerank()` → BGE Reranker 服务
4. `agent.DiagnosisAgent` 的 StateGraph → LangGraph + RedisSaver Checkpointer
5. `tools` Provider env 切换真实端点（SCADA /api/login Basic Auth、ERP、EAM）
6. `utils.Trace` → OpenTelemetry GenAI / Langfuse（私有化）

配置见 `industrial_agent/config.py`；部署编排见 `../部署/`；评测见 `../测试/`。
