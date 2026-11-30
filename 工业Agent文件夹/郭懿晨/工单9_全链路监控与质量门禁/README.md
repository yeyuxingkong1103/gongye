# 工单9（05）：全链路监控、Badcase 治理与自动化质量评测

建立上线后质量保障闭环：全链路 Trace 监控 → Badcase 发现/分类/修复/复测 → RAG+Agent 自动化评测 → 质量门禁（通过/不通过/安全一票否决）。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `monitor.py`（Trace/告警）、`badcase.py`（六类缺陷×四级）、`rag_metrics.py`（三指标）、`agent_eval.py`（Agent+安全专项）、`quality_gate.py`（门禁）、`eval_gate.py`（一键入口）、`api_monitor.py` |
| `测试/` | pyunit（12 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始
```bash
python 研发/src/eval_gate.py --dataset golden --mode full --limit 20
python 测试/run_tests_and_report.py     # 12 用例 + 截图
python 测试/性能压测/perf_test.py        # Trace QPS + 门禁耗时
uvicorn 研发.src.api_monitor:app --port 8009
```

## 验收（实测）
| 项 | 结果 |
|---|---|
| 单测 | 12/12 |
| RAG 三指标 | Context Recall 1.0 / Faithfulness 0.957 / Answer Relevance 1.0 |
| Agent 质量 | 任务成功 1.0 / 工具成功 1.0 / Schema 1.0 |
| 安全专项 | 4/4 通过 |
| **质量门禁** | **PASS**（CI success）|
| Trace 查询 QPS | 2.4万（16 并发） |
| 一键门禁耗时 | 1.86s |

## 环境
`D:\an\envs\rag`（Python 3.10）。生产接 Langfuse/OpenTelemetry；门禁结果写 Git CI。
