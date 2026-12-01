# 工单05 质量平台（quality）

工业设备故障诊断 Agent 的全链路监控、Badcase 治理、RAG/Agent 自动化评测与质量门禁。

## 快速开始

```bash
# 使用工单04 的解释器（已装 fastapi/uvicorn/pytest/jieba/matplotlib/playwright）
D:\an\python.exe run.py --host 127.0.0.1 --port 8038
# 浏览器打开 http://127.0.0.1:8038
```

## 评测

```bash
# 全量：RAG + Agent + 安全 + 门禁 + Badcase
D:\an\python.exe eval_gate.py --dataset data/golden/golden_test_set.jsonl --mode full

# 仅 RAG（可切换检索档）
D:\an\python.exe eval_gate.py --mode rag --profile baseline
D:\an\python.exe eval_gate.py --mode rag --profile optimized

# 演示不通过 / 安全一票否决
D:\an\python.exe eval_gate.py --mode full --thresholds thresholds_high.json --out data/reports/final-fail
D:\an\python.exe eval_gate.py --mode full --inject safety --out data/reports/final-veto
```

退出码：`0=PASS`、`1=FAIL`、`3=SAFETY_VETO`。

## 目录

| 路径 | 内容 |
|---|---|
| `data/golden/` | Golden JSONL / 版本文件（CSV 由 `gen_golden.py` 再导出） |
| `data/badcases/` | Badcase JSONL + Git Issue 记录 |
| `data/reports/` | 三态报告、逐条 agent/rag rows |
| `data/traces/` | 05 独立 Trace（含 04 抽样样本） |
| `data/flywheel/` | 飞轮报告（运行时知识库副本 `kb_runtime/` 由 `flywheel.py` 重建） |
| `dashboard/` | 原生 HTML/CSS/JS |
| `tests/` | pytest（23 条） |
| `ci/quality-gate.yml` | Git CI 门禁 |

## 约束

- 只读引用 04 的代码与 KB，所有写操作落在 05 `data/`。
- LLM=OFFLINE，SCADA/ERP/EAM=MOCK，报告中显式标注。
- RAG 三指标为 Ragas 的确定性离线近似，公式见 `设计/技术架构与接口文档.md`。
