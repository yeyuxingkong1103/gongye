# 模型与 Prompt 版本矩阵（工单03-3）

| 版本 | 评测日期 | 模型 | 量化 | Prompt 版本 | Commit SHA | 诊断准确率 | 备注 |
|---|---|---|---|---|---|---|---|
| v0.1 | 2026-11-27 | TEMPLATE_PROMPT_CONCAT_PROXY | N/A | P1-基础 | SIMULATED | 0.93 置信度 | 离线代理，无真实 LLM |
| v0.2 | 2026-11-27 | TEMPLATE_PROMPT_CONCAT_PROXY | N/A | P2-安全隔离 | SIMULATED | 注入成功率 0 | 增加 UNTRUSTED_DATA 隔离 |

## 回滚说明

Prompt 变更须在 Git 独立提交并标注 `prompt: scope`；本矩阵与评测结果同 Commit 归档。
回滚：切换到历史 Commit → 重新运行 `python coding/wo3_agent_run.py` → 对比本矩阵记录。
