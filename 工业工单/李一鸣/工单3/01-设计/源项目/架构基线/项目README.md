# 工单3：工业设备故障智能诊断与工单管理 Agent

交付根目录是 `D:\工单\工单3`。原始桌面目录保留不动，原始 21 个文件的完整副本位于 `原始资料\`，复制哈希和 ZIP 条目核对见 `reports\delivery_manifest.json`。

## 运行

在 Windows PowerShell 中执行：

```powershell
cd D:\工单\工单3
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

浏览器打开 `http://127.0.0.1:8765`。也可以双击 `启动系统.cmd`。停止服务使用 `停止系统.cmd` 或 `scripts\stop.ps1`。本地演示账号和随机密码只写入 `data\runtime\demo_credentials.txt`，不要复制到聊天、日志或 Git。

## 已交付内容

- 全部源材料识别：9 份 PDF 共 114 页和 10 张原型图完成渲染、版面 JSON、逐行 OCR；每行保留置信度和待人工核验标记。
- 知识工程：19 个 Markdown 实际解析为 203 个带来源哈希的 Chunk，生成固定 500/50 对照块、Parent-Child 块、100 条 Golden 和 100 条专家队列、100 条图谱边及 Neo4j 导入草稿。
- Agent 闭环：黑话改写、注入隔离、Dense/BM25 并发代理、RRF、图谱证据、SCADA Mock、LangGraph SQLite Checkpoint、人工中断、LOTO 首步、低置信度转人工、审批/回填/专家复核/脱敏/知识候选快照。
- 接口和页面：本地 HTTP 服务、MCP stdio 动态发现 3 个工具、工单状态操作、Trace/Badcase/质量门禁、桌面和移动页面。
- 工程工具：启动/停止/安装脚本、备份恢复自测、源文件清单、验收矩阵工作簿和本地验证报告。

## 验证结果

- `reports\unit_tests.txt`：19/19 通过。
- `reports\http_acceptance.json`：9 项 HTTP 端到端检查通过；8 并发 40 次本地代理请求全部成功。
- `reports\browser_acceptance.json`：桌面 1440px、移动 390px 无横向溢出，诊断结果可渲染。
- `reports\backup_restore_test.json`：33 个文件恢复，哈希全部匹配。
- `reports\quality_gate_latest.json`：安全注入 5/5 拦截、安全失败 0，但门禁为 BLOCKED。
- `reports\retrieval_comparison.json`：增强代理 Hit@3 0.84，低于 0.917 目标；本地代理不等同 BGE。
- 交付矩阵与 ROI 输入在 `reports\工单3_交付验收矩阵.xlsx`，渲染预览在 `reports\delivery_summary.png`。

## 生产验收阻断项

当前环境没有 Qwen72B/vLLM 权重、真实 SCADA/ERP/EAM 凭证、生产 IAM、专家签核、Ragas/真实 LLM 评测、远程 PR 审阅环境或运行中的 Docker daemon。因此这些要求只提供了契约、Mock、配置或验证入口，报告中均标记为未验证；没有把模拟数据当作生产结果，也没有伪造提交、PR、签名、GPU 吞吐或 3.2 倍并发指标。

原始资料中 PDF 示例的 `ERR04/IGBT/SP-INV-IGBT-03` 与随附故障库、库存表存在冲突。系统会标记证据缺口，禁止用相似案例推断根因，也不会把未知库存当作有货。

## 目录

`app/` 服务、诊断、认证、工作流和记忆；`contracts/` JSON Schema 与工具契约；`configs/` Prompt/检索参数；`data/` 生成资产和运行数据；`docs/requirements/` PDF 文本；`docs/source_recognition/` 页面识别/OCR；`knowledge_base/` 解压知识包；`vendor/` Scada-LTS 解压源码；`deployments/` Docker/Compose/迁移；`scripts/` 构建、验收、备份和运维脚本；`reports/` 证据与报告。
