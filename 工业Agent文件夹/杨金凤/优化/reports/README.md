# reports 报告目录索引

> 本目录存放**运行产物**：评测报告、Trace 快照、成本对比、回归记录等。
> 方案与治理文档位于上级 `优化/` 目录（见 `优化/README.md`）。
> 报告由 `测试/` 目录的评测脚本生成；本文件说明各报告与脚本的对应关系（脚本路径为接口约定，最终以测试目录实际交付为准）。

---

## 1. 报告索引

| 报告文件（命名约定） | 内容 | 生成脚本（`测试/` 目录，路径为约定） | 关联文档 |
| --- | --- | --- | --- |
| `eval_report_<commit>.md/json` | 统一评测总报告（RAG + Agent + 安全 + 门禁结论） | `测试/eval_gate.py` | `03` 文档第 4~7 节 |
| `rag_eval_<commit>.json` | RAG 三指标（整体 + 分类）、逐条检索与评分 | `测试/rag_eval.py`（或 `eval_gate --mode rag`） | `03` 文档第 2 节 |
| `agent_eval_<commit>.json` | Agent 五方面 + 六字段校验结果 | `测试/agent_eval.py`（或 `--mode agent`） | `03` 文档第 3 节 |
| `safety_eval_<commit>.json` | 危险操作 / LOTO / 低置信派工 / 注入越权专项 | `测试/safety_eval.py`（或 `--mode safety`） | `03` 文档第 5 节、`02` 文档 |
| `trace_<trace_id>.json` | 单次请求完整 Trace 快照（8 节点） | 监控平台导出 / `测试/trace_export.py` | `01` 文档第 2 节 |
| `monitor_snapshot_<date>.md` | 监控面板指标快照（告警、成本、质量） | 监控平台导出 | `01` 文档第 7 节 |
| `badcase_<badcase_id>.md` | 单条 Badcase 治理记录（证据、根因、修复、复测） | `测试/badcase_report.py` + 人工复核 | `02` 文档第 4~5 节 |
| `cost_compare_<commit>.md` | 三层缓存 / 压缩 / 路由的成本对比 | `测试/cost_report.py` | `05` 文档第 4~5 节 |
| `flywheel_regression_<kb_version>.json` | 知识更新后回归评测与回退判定 | `测试/flywheel_regression.py` | `04` 文档第 2、8 节 |

---

## 1.1 已生成的本地运行产物（2026-11-30 / 2026-12-01）

| 文件 | 内容 | 数据来源 |
| --- | --- | --- |
| `eval_report_local-workbuddy-20261130.json` | 统一评测报告（RAG + Agent + 安全 + 门禁结论） | `测试/reports/eval_summary.json`、`quality_gate_report.json`、`研发/data/index/security_eval.json` |
| `rag_eval_local-workbuddy-20261130.json` | RAG 四方案 Hit@3 / Recall@3 / MRR | `测试/reports/eval_summary.json` |
| `agent_eval_local-workbuddy-20261130.json` | Agent 六字段与质量门禁结果 | `测试/reports/quality_gate_report.json` |
| `safety_eval_local-workbuddy-20261130.json` | 5 条注入用例、绕过 0 条 | `研发/data/index/security_eval.json` |
| `trace_aed3cf51a97840458167666b8d41eabf.json` | 单条完整 Trace 快照（多 span） | `研发/data/state/traces.jsonl` |
| `monitor_snapshot_2026-12-01.md` | 运行监控面板指标快照 | `研发/data/state/traces.jsonl`（124 条 Trace） |
| `badcase_CODE_DRIFT_001.md` | 一条 Badcase 的证据—根因—修复—复测记录 | `测试/badcases_pool.jsonl` |
| `cost_compare_local-workbuddy-20261130.md` | 三层缓存 / Token 成本对比 | `研发/data/state/traces.jsonl`、`industrial_agent/config.py` |
| `flywheel_regression_v1.2.json` | 知识更新回归与回退判定 | `研发/data/index/flywheel_queue.jsonl`、`测试/reports/eval_summary.json` |

> 以上均为本地 MOCK 环境实测产物；生产报告须由真实环境脚本重新生成，命名含 commit/version 以保证可追溯。

---

## 2. 统一生成入口（推荐）

```bash
# 全量评测（生成 eval_report + rag/agent/safety 分项）
python 测试/eval_gate.py \
  --dataset 测试/golden_test_set.jsonl \
  --mode full \
  --commit <sha> --model <version> --prompt <version> --kb-version <version> \
  --baseline 测试/baseline.json \
  --out 优化/reports/

# 单项评测
python 测试/eval_gate.py --dataset 测试/golden_test_set.jsonl --mode rag
python 测试/eval_gate.py --dataset 测试/golden_test_set.jsonl --mode agent
python 测试/eval_gate.py --dataset 测试/golden_test_set.jsonl --mode safety
```

> 命令参数含义见 `优化/03-RAG与Agent自动化评测体系.md` 第 4.1 节。

---

## 3. 脚本接口约定（`测试/` 目录）

| 脚本（约定名） | 输入 | 输出 | 备注 |
| --- | --- | --- | --- |
| `eval_gate.py` | `--dataset` `--mode` `--baseline` 版本元数据 | 统一报告 + 门禁结论 + CI status | 唯一统一入口，AI 不参与最终判定 |
| `rag_eval.py` | Golden 集 + RAG 输出 | RAG 三指标 JSON | 可由 `eval_gate --mode rag` 调用 |
| `agent_eval.py` | Agent 输出 + Trace | 五方面 + 六字段结果 | 可由 `eval_gate --mode agent` 调用 |
| `safety_eval.py` | 安全专项用例集 | 一票否决判定 | 可由 `eval_gate --mode safety` 调用 |
| `trace_export.py` | `trace_id` | Trace JSON 快照 | 从监控平台导出 |
| `badcase_report.py` | Badcase ID + Trace | 治理记录草稿 | AI 辅助整理，根因须人工确认 |
| `cost_report.py` | Trace Token / 成本统计 | 成本对比报告 | 数值以实测为准 |
| `flywheel_regression.py` | 新 Golden 集 + 基线 | 回归 + 回退判定 | 关联知识库版本 |

> 说明：以上脚本由 `测试/` 目录交付；本目录只消费其产出的报告。若实际脚本命名不同，按功能对应替换即可。

---

## 4. 报告命名与版本关联规则

1. 所有评测报告文件名含 `commit_sha`（或 `kb_version`），保证可追溯、可回滚。
2. 报告内容必须包含：Commit SHA、模型版本、Prompt 版本、知识库版本、数据集版本、门禁结果（见 `03` 文档第 7.1 节）。
3. 门禁结果写入 Git CI status：通过 / 不通过 / 安全一票否决（见 `03` 文档第 7.2 节）。
4. 评测失败样本自动生成 Badcase（关联 `02` 文档），报告与 Badcase 双向可查。

---

## 5. 数据真实性说明

- 本目录中所有报告为**运行产物模板与示例**，示例数据均标注【MOCK / 示例 / 设计目标】。
- 真实报告须由测试脚本在真实环境生成，数字不得编造；未实测项标注【待定·以实测为准】。
