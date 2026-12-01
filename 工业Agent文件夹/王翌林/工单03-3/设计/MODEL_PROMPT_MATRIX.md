# MODEL_PROMPT_MATRIX — 模型 / Prompt / Schema 版本矩阵

> 目的：保证每次评测所用的**模型版本、量化方式、Prompt 版本、Schema、Agent 配置、
> 代码 Commit** 都可追溯、可复现、可回滚。Prompt 变更必须独立提交并在提交信息中
> 标注 `prompt: <scope>`，禁止只改数据库或本地笔记。

## 1. 当前生效矩阵（v1.0.0）

| 项目 | 版本 / 标识 | 文件 | SHA-1（前 12 位） | 备注 |
|---|---|---|---|---|
| 代码 Commit | `7da38fb`（基线） | - | - | 单体+注入+多 Agent 合并后 |
| 模型后端 | `mock` | `研发/src/wo033/common/llm_mock.py` | - | 确定性规则组织证据，不编造测点 |
| 模型名 | `mock-industrial-diagnosis-v1` | `common/config.py` | - | `WO033_LLM_MODEL` 可覆盖 |
| 量化方式 | 无（Mock） | - | - | 接 vLLM 时记录 `awq/gptq/fp16` |
| 系统 Prompt | `diagnosis-prompt-v1` | `研发/configs/prompts/diagnosis_v1.md` | `599e08e585ba` | 默认评测使用 |
| 压缩版 Prompt | `diagnosis-prompt-v2` | `研发/configs/prompts/diagnosis_v2_compressed.md` | `854dafa0dd5b` | LLMLingua/规则压缩后的前缀 |
| Few-shot | `fewshot-v1` | `研发/configs/prompts/fewshot.yaml` | `839db1cdb278` | 2 条示例 |
| 诊断 Schema | `IndustrialFaultDiagnosis` | `设计/configs/schema/diagnosis_schema.json` | `178b7bf846e1` | 六字段，`additionalProperties=false` |
| 单体 Agent 配置 | `wo033-single-77b224b1` | `研发/configs/agent/single.yaml` | `77b224b1e7a5` | 步数/预算/权重/阈值 |
| 多 Agent 配置 | `wo033-multi-0ea3028b` | `研发/configs/agent/multi.yaml` | `0ea3028bdb2c` | Handoff 上限、委派顺序 |
| 安全规则库 | `safety-ruleset-v1` | `研发/configs/safety/electrical_safety_rules.json` | - | 十条红线 + 3 类高风险 |

服务启动时 `/health` 会返回 `config_version`、`prompt`、`schema_sha1`，
单次诊断的 `output.meta.model` 会写入 `prompt_version / prompt_sha1 / schema_sha1 /
commit_sha`，可与本矩阵逐项核对。

## 2. 评测记录

| 日期 | 实验 | Prompt | 模型 | Schema | 配置 | Commit | 结果文件 |
|---|---|---|---|---|---|---|---|
| 2026-11-30 | 单体基线 | v1 | mock-v1 | 178b7bf8 | single-77b224b1 | 7da38fb | `优化/reports/eval_single.json` |
| 2026-11-30 | 多 Agent | v1 | mock-v1 | 178b7bf8 | multi-0ea3028b | 7da38fb | `优化/reports/eval_multi.json` |
| 2026-11-30 | 成本三组 | v1 / v2 | mock-v1 | 178b7bf8 | single-77b224b1 | 7da38fb | `优化/reports/cost_comparison.json` |
| 2026-11-30 | 注入防护 | v1 | mock-v1 | 178b7bf8 | single-77b224b1 | 7da38fb | `优化/reports/injection_report.json` |
| 2026-11-30 | 记忆治理 | v1 | mock-v1 | 178b7bf8 | single-77b224b1 | 7da38fb | `优化/reports/memory_report.json` |
| 2026-11-30 | SCADA 场景 | v1 | mock-v1 | 178b7bf8 | single-77b224b1 | 7da38fb | `优化/reports/scada_report.json` |
| 2026-11-30 | 性能压测 | - | - | - | - | 7da38fb | `优化/reports/perf_report.json` |

## 3. Prompt 变更流程与回滚

1. 修改 `configs/prompts/*.md` 或 `fewshot.yaml`；
2. 独立提交，提交信息格式：`prompt: diagnosis-v3 调整证据引用约束`；
3. 更新本矩阵的 SHA-1 与版本号；
4. 运行 `python3 优化/scripts/run_eval.py --stages single,cost`，把结果写入「评测记录」；
5. 如效果回退：`git revert <prompt-commit>` 或 `git checkout <old-commit> -- configs/prompts/`，
   重新跑同一 Golden Set，确认指标恢复；
6. Schema 变更需同步升级 `设计/configs/schema/diagnosis_schema.json` 并重跑 Schema 合规用例（19 条）。

## 4. 模型切换记录

| 日期 | 后端 | 模型 | 量化 | guided | 说明 |
|---|---|---|---|---|---|
| 2026-11-30 | mock | mock-industrial-diagnosis-v1 | - | false | 默认离线，无 Key/GPU |
| - | openai 兼容 | qwen2.5-7b-instruct | fp16 | true | 示例配置，需在 `部署/.env` 填入端点后自行实测 |

> 真实模型切换后必须重跑 `--stages single,cost` 并更新第 2 节，禁止用 Mock 结果冒充真实模型效果。
