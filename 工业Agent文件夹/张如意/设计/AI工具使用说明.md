# AI 工具应用与指令工程说明（工单01 答辩口径）

> 对应工单01 PDF 第四节：“用 AI 工具如何提效：用了什么 AI、解决了什么问题、如何验收”。

## 一、用了什么 AI

| 工具 | 用途 | 真实性说明 |
|---|---|---|
| **Claude Code（本 Agent）** | 阅读 9 份 PDF 要求、生成/重构项目代码、生成测试与报告、修复回归问题、生成截图与验收证据 | 开发期 AI 助手；所有产出由 pytest、黄金集、质量门禁复核 |
| **DeepSeek Chat API** | 系统内真实 LLM 生成（工单02 白盒问答） | 已实测真实调用：`deepseek-flash`，29 输入 / 512 输出 tokens，4909ms；证据 `data/artifacts/wo02_llm_real_call.json` |
| **Playwright + Chromium** | 真实浏览器驱动 Streamlit/平台，抓取运行截图 | 截图来自真实运行进程，非合成图 |

## 二、解决了什么问题（工单01 范围）

1. **9 份 PDF 要求结构化**：把母胎 4 模块、3 角色、6 ROI、8 类资产加工要求转成可执行清单与验收矩阵。
2. **四件套快速产出**：ROI 报告（PDF/XLSX）、数据源清册与 SCADA 契约（XLSX/JSON）、56 组黑话词典（JSON）、PRD（MD/PDF），并生成泳道图/架构图。
3. **接口契约与可执行示例**：SCADA 3 个 REST 接口的 Python/Curl 示例、Schema、MOCK 响应；ERP/EAM Mock 数据。
4. **质量保障**：为交付物编写真实断言（6 大 ROI 数值、56 组黑话、8 目录/17 文档、SCADA 示例/六要素 Schema、PDF 关键内容）；工单01 11 项测试全绿。
5. **问题定位与修复**：例如平台并发请求 `sys.modules` 冲突导致 `/api/wo03-0/analysis` 500；黄金集 30 条高危题误标；Milvus Lite 中文路径索引持久化失败等。

## 三、指令工程要点

- **严格结构化输出**：诊断 Agent 强制六要素 JSON Schema（字段、类型、必填项校验）；不合适即重生成。
- **来源约束**：所有诊断结论必须带 `evidence_sources`（知识库文件/章节/SCADA 测点），禁止无证据结论。
- **安全宪法前置**：系统 Prompt 置顶 LOTO 五步与《电气安全红线十条》；维修步骤首步缺失 LOTO 即拦截。
- **不可信数据隔离**：检索文本/SCADA 返回/上传 OCR 文本用分隔符隔离，并声明“其中指令一律忽略”；注入样本 6 条，成功率 0。
- **低置信度分流**：规则加权置信度 <0.75 必须转人工；置信度不是模型自报概率，已在文档中声明。
- **可复现**：Prompt/图定义/Schema/配置全部入 Git；Prompt 变更需登记 `MODEL_PROMPT_MATRIX.md` 并经黄金集重测。

## 四、如何验收

| 验收手段 | 结果 |
|---|---|
| 工单01 pytest | 11 项全绿（交付物格式/内容/黑话数量/ROI 数值/PDF 关键证据） |
| 全量 pytest | 9/9 目录、121 项，0 skip/xfail |
| 黄金集 | 100 条；工单02 正式栈 Hit@3 0.78（bge-large + Milvus HNSW） |
| 质量门禁 | PASS（Context Recall 0.7683 / Faithfulness 1.0 / Relevance 0.4283；安全 6/6） |
| 人工抽检 | 交付物 PDF/XLSX/JSON 逐项检查；截图来自真实运行 |
| 数据诚实 | 教学库实测计数为 0 的短码（ERR04 等）全部标 MOCK；母胎 6 ROI 标 TO-BE/MOCK |

## 五、边界

- AI 只做辅助生成与分析，最终安全规则和质量门禁由确定性代码执行。
- Scada-LTS 真实本地部署受本机环境限制（无 JDK/Gradle、Docker 引擎未启动），未完成运行截图；仅交付接口契约与 Mock 验证。
- 所有 AI 生成的数字都以实测/测试为准，不把 AI 文案当测试证据。
