# AI 使用与证据记录

本项目只记录本地研发过程中实际使用的工具和结果：

| 用途 | 工具/方式 | 结果 | 限制 |
| --- | --- | --- | --- |
| PDF 页面文字与图像识别 | PyMuPDF、RapidOCR ONNX | 114 页 + 10 张原型图形成 JSON/OCR | 表格跨页关系、CAD、电气拓扑仍需人工复核 |
| 知识切块与 Golden 初稿 | Python 脚本 | 203 chunks、100 Golden、100 专家队列 | Golden 从来源摘录自动生成，签核 0 |
| 检索对照 | 本地词项 cosine proxy、BM25、RRF | baseline/hybrid 逐条报告 | 不是 BGE 1024 维，也不是 Ragas |
| Agent 编排 | LangGraph + SQLite checkpointer | 中断、恢复、预算和状态测试 | 多 Agent handoff 仍是候选标签，不是并行生产 Agent |
| 页面验收 | 已安装 Chrome + Playwright | 桌面/移动截图与溢出检查通过 | 仅本地 Mock 服务 |
| 质量门禁 | Python `eval_gate.py` | 安全 0 失败，因专家签核 0 而 BLOCKED | 不能替代工业专家与真实模型验收 |

任何模型权重、密钥、生产数据或真实专家签名都没有写入项目。报告中的 `MOCK`、`UNKNOWN`、`PENDING` 和 `BLOCKED` 是实际状态。
