# 工单6（03-3）：工业设备故障智能诊断 Agent 研发

基于 LangGraph 思路的工业故障诊断 Agent：黑话识别 → 增强检索 → SCADA → 多源证据融合 → 根因推理 → 置信度 → 安全红线校验 → 人工审核判定 → 结构化六要素 JSON；配套 SCADA 工具、三层记忆、注入防护。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `scada_tool.py`、`evidence_fusion.py`、`confidence.py`、`memory.py`、`diagnosis_agent.py`、`api_agent.py` |
| `测试/` | pyunit（12 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始
```bash
python 研发/src/diagnosis_agent.py        # 打印六要素 JSON
python 测试/run_tests_and_report.py        # 12 用例 + 截图
python 测试/性能压测/perf_test.py          # QPS/时延
uvicorn 研发.src.api_agent:app --port 8006
```

## 验收（实测，ERR04 场景）
| 项 | 结果 |
|---|---|
| 单测 | 12/12 |
| 六要素 | 齐全、Schema 合规 |
| 置信度 | 0.89（≥0.75，自动流） |
| 安全 | 首步 LOTO，5 关键词齐全，safety_passed |
| 备件 | SP-INV-IGBT-03 |
| 注入防护 | 注入片段剥离，仍强制 LOTO |
| 记忆 | 短期/情景/长期三层有数据 |
| 性能 | QPS ~294，p95 70ms@16；冷 35.9ms / 热 3.6ms |

## 环境
`D:\an\envs\rag`（Python 3.10，含 langgraph/langchain）。生产态 Qwen/DeepSeek + vLLM + SCADA 实机。
