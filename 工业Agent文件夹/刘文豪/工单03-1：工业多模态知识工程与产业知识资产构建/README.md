# 工单4（03-1）：工业多模态知识工程与产业知识资产构建

把 8 大目录工业文档解析为可被 Agent 理解/检索/推理的结构化知识资产：并发解析 → 知识抽取 → 五元组图谱 → 三方案切块（固定/锚点/Parent-Child）→ 向量入库 → 分层存储。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `parser.py`（异步解析+超时重试）、`extractor.py`（Pandas 清洗+抽取）、`multimodal.py`（图纸/表格识别）、`graph_builder.py`（五元组+Neo4j Cypher）、`knowledge_pipeline.py`（编排+三方案评测）、`api_knowledge.py` |
| `测试/` | pyunit（13 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始
```bash
python 研发/src/knowledge_pipeline.py     # 全流水线 + 三方案 Hit@3
python 测试/run_tests_and_report.py        # 13 用例 + 截图
python 测试/性能压测/perf_test.py          # QPS/时延曲线
uvicorn 研发.src.api_knowledge:app --port 8004
```

## 验收（实测）
| 项 | 结果 |
|---|---|
| 单测 | 13/13 |
| 并发解析加速比 | **7.0x**（19 文件，并发 4） |
| 三方案 Hit@3 | 固定 55.6% → 锚点 **86.7%** → Parent-Child **87.8%** |
| 知识抽取 | 51 条，复核队列可控 |
| 图谱 | 193 节点 / 154 关系，ERR04 五元组可溯源 |
| Cypher | 332 条 MERGE |
| 并发 QPS | 图谱 4.1万 / 锚点检索 360（16 并发） |

## 环境
`D:\an\envs\rag`（Python 3.10）。生产态 MinerU + Qwen-VL + Milvus + Neo4j 通过环境变量切换。
