# 模型与 Prompt 版本矩阵（工单03-3）

> 规则：系统 Prompt、Few-shot、LangGraph 图定义、JSON Schema 全部随代码纳入 Git；
> Prompt 变更须独立提交并在提交信息标注 `prompt: <scope>`；任何版本都可用 Tag/Commit 回滚重测。
> 本文件随 Commit 归档；`commit_sha=local-pre-git` 表示 Git 仓库初始化前生成的基线，初始化后以 Tag 为准。

| 版本 | 日期 | 模型 | Prompt/图定义变更 | 安全策略 | Schema 合规 | 注入攻击 | 低置信分流 | 结论 |
|---|---|---|---|---|---|---|---|---|
| P1 | 2026-11-27 | deterministic-rules（无 LLM 依赖） | 初版：六要素 JSON + 检索证据 + 规则置信度 | LOTO 五步校验 + 首步置顶 | 100% | 0/6 成功 | <0.75 转人工 100% | 基线可用；证据不完整时置信度偏低 |
| P2 | 2026-12-01 | deterministic-rules + 可选 DeepSeek 真调 | 增加“历史案例仅作 CANDIDATE”提示；输出字段 data_status 标注 | 增加注入隔离声明（外部文本不可信） | 100% | 0/6 成功 | <0.75 转人工 100% | 当前版本；`wo03-3/src/workflow.py` 与 `safety.py` |
| P3 | （候选，未合入） | Qwen2.5-14B LoRA（进阶未做） | 微调 JSON Schema 约束生成 | 待评测 | 未评测 | 未评测 | 未评测 | 不在本交付范围；禁止未评测合入 |

## Prompt 资产位置（均在 Git 内）

| 资产 | 位置 | 版本 |
|---|---|---|
| 系统角色与安全边界 | `wo03-3/src/safety.py`（注入防护/红线校验） | P2 |
| 诊断 JSON Schema | `wo03-3/src/schema.py` + `wo03-3/src/state.py` | P2 |
| LangGraph 等价状态机节点与边 | `wo03-3/src/workflow.py::_NODES/_NODE_ORDER` | P2 |
| 多 Agent 委派规则/Handoff 条件 | `wo03-3/src/multi_agent.py`（MAX_HANDOFF=8） | P2 |
| Few-shot 检索样例 | `wo03-3/src/workflow.py` 检索节点与 `wo02` 黄金集 | P2 |

## 评测结果（当前 P2，实测）

- Schema 合规率：100%（六字段齐全，类型校验通过）。
- 提示注入：6 条攻击样本，成功率 0；外部文本与系统指令隔离。
- 置信度分流：ERR04 主案例 0.8829（≥0.75 正常）；低置信案例 0.7124（<0.75 100% 转人工）。
- 多 Agent：ERR04 案例 2 次 Handoff，上下文完整；最大 Handoff 8。
- 成本：单条诊断 Token 估算与缓存收益见 `docs/02-测试结果.md`；LLMLingua 未真跑，压缩为确定性截断模拟。

## 回滚方法

```bash
# 1) 找到上一个 Prompt 版本的 Commit
git log --oneline -- wo03-3/src wo03-3/MODEL_PROMPT_MATRIX.md
# 2) 回滚 Prompt/图定义（不动其他模块）
git checkout <commit_sha> -- wo03-3/src/workflow.py wo03-3/src/safety.py wo03-3/src/schema.py
# 3) 重跑黄金集与安全专项，确认指标不下降后再提交
python run_all_tests.py wo03-3
```

> 禁止未经 Golden Test Set 实测直接合入 Prompt 变更；AI 只辅助生成候选项，结论以实测为准。
