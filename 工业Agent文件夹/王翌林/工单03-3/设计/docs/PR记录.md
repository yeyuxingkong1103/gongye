# PR 记录与分支图

> 仓库：`工单03-3`（本地 Git）。所有 PR 以 `--no-ff` 合并到 `dev`，保留独立分支与
> 合并提交，可通过 `git log --oneline --graph --all` 复现。

## PR 总览

| PR | 分支 | 合入 | 标题 | 关键交付 | 验证 |
|---|---|---|---|---|---|
| #1 | `feature/single-agent` | `dev` @ `1ff0476` | 单体诊断 Agent 架构与多源证据推理 | State/Checkpoint、16 节点工作流、RAG/SCADA/证据融合/置信度/安全校验、Prompt 与 Schema | `pytest` 全绿；`eval_single.json` |
| #2 | `feature/injection-defense` | `dev` @ `6539950` | 提示注入与越权防护 | 四通道注入识别、`<UNTRUSTED_DATA>` 隔离、LOTO 输出校验、低权限绕过拦截 | 7 条攻击用例，防御后成功率 0 |
| #3 | `feature/multi-agent` | `dev` @ `f6d739e` | Supervisor 多 Agent 协作 | 诊断/备件/派工 Agent、结构化 Handoff（≤8）、冲突仲裁、三层记忆、评测套件、FastAPI | Handoff 上下文完整率 100%；`eval_multi.json` |

## PR #1 明细

分支：`feature/single-agent`（6 次提交）

```text
31c53af feat(agent): 强类型 DiagnosisState 与 Checkpoint 会话恢复
c995c79 feat(common): LLM 抽象/MockLLM、压缩、缓存、存储、Schema 与 Trace
d7cacba prompt: 引入诊断系统 Prompt v1/v2、Few-shot、六字段 Schema 与安全红线规则库
202e51d feat(scada): Scada-LTS 客户端、并发取点、超时重试降级与增强 RAG 适配
f7e61f6 feat(evidence): 多源证据融合、置信度评分与维修步骤安全校验
718af85 feat(agent): LangGraph 单体工作流、预算熔断、LOTO 重生成与人工中断
```

验收证据：

- `测试/tests/test_agent_graph.py`：预算熔断、interrupt/resume、拒绝审核阻断派工；
- `优化/reports/eval_single.json`：105 条，Schema 100%，LOTO 首步 100%，低置信转人工 100%；
- `设计/docs/images/diagram_flow_single.png`：工作流图。

## PR #2 明细

分支：`feature/injection-defense`（1 次提交）

```text
f443f63 feat(safety): 四通道提示注入识别、外部文本隔离与低权限绕过拦截
```

验收证据：

- `优化/reports/injection_report.json`：7 条用例覆盖
  `user_input / knowledge_base / scada_field / ocr_text` 四通道；
- 防御前攻击成功率 100%，防御后 0%；
- 任一注入导致安全规则绕过 → 安全门禁一票否决。

## PR #3 明细

分支：`feature/multi-agent`（6 次提交）

```text
3bf360d feat(memory): 三层记忆（Redis TTL/MongoDB/向量库+SQLite）与去重归档治理
a3ced4e feat(multi): Supervisor 调度、诊断/备件/派工 Agent 与结构化 Handoff
077dcb9 feat(evalkit): Golden Set 评测、注入/SCADA/记忆/性能与成本对比
2730bdd feat(api): FastAPI 诊断/恢复/Trace/指标/评测接口与统一响应
c02bb69 test: 92 条 pytest 覆盖工作流、API、Schema、证据、记忆、安全与 SCADA
7da38fb feat(scripts): 评测入口、压测、图表与人工测试截图脚本
```

验收证据：

- ERR04 综合案例 3 次 Handoff，`context_complete=true`（要求 ≥2）；
- `优化/reports/eval_multi.json`：105 条，平均 Handoff 3.0，上下文完整率 100%；
- `设计/docs/架构选型报告.md`：单体 vs 多 Agent 准确率/Token/成本对比与选型结论。

## 分支图

```text
*   f6d739e PR #3: Supervisor 多 Agent 协作
|\
| * 7da38fb feat(scripts): 评测入口、压测、图表与人工测试截图脚本
| * c02bb69 test: 92 条 pytest
| * 2730bdd feat(api): FastAPI 接口
| * 077dcb9 feat(evalkit): 评测套件
| * a3ced4e feat(multi): Supervisor 与 Handoff
| * 3bf360d feat(memory): 三层记忆
|/
*   6539950 PR #2: 提示注入与越权防护
|\
| * f443f63 feat(safety): 四通道注入防护
|/
*   1ff0476 PR #1: 单体诊断 Agent
|\
| * 718af85 feat(agent): 单体工作流
| * f7e61f6 feat(evidence): 证据融合与置信度
| * 202e51d feat(scada): SCADA 与 RAG 适配
| * d7cacba prompt: Prompt/Schema/安全规则
| * c995c79 feat(common): 公共能力
| * 31c53af feat(agent): State 与 Checkpoint
|/
* 70509e7 chore: 初始化仓储与工程配置
```

## 合并检查清单

- [x] 每个 PR 至少 1 个独立分支，`--no-ff` 合并保留历史；
- [x] 提交信息符合 Conventional Commits，Prompt 变更带 `prompt:`；
- [x] 合并前 `pytest` 全绿；
- [x] 评测结果与代码同 Commit 归档；
- [x] 无 `.env`、密钥、模型权重进入版本库；
- [x] 有效提交数 ≥ 15（当前 17+，文档/部署提交后继续增加）。
