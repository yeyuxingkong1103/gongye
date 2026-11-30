# 工单02：MVP + 验证型工单 —— 最小运行闭环搭建与测试

本工单交付一个**可运行、可观测、可量化缺陷**的通用 RAG MVP：固定字符切块 + 单路稠密检索 + 简单 Prompt，故意保留工业场景缺陷，作为工单03 智能化升级的对照基线。

## 目录结构

| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档（HTTP JSON） |
| `研发/src/` | `mvp_pipeline.py`（RAG 流水线）、`api_mvp.py`（FastAPI）、`app_mvp_debugger.py`（Streamlit）、`badcase_pool.py`、`eval_mvp_pipeline.py` |
| `测试/` | 自动化测试（pyunit）、人工测试用例、截图、JMeter 压测计划与报告 |
| `优化/` | 优化报告 |
| `部署/` | conda 安装/启动/停止脚本、requirements |

## 快速开始（Windows / Linux 通用）

```bash
# 1. 安装依赖（推荐 python 3.10）
pip install -r 部署/requirements.txt

# 2. 跑单元测试并生成截图
python 测试/run_tests_and_report.py

# 3. 跑基线评测（100 条黄金集）
python 研发/src/eval_mvp_pipeline.py

# 4. 启动白盒调试台
streamlit run 研发/src/app_mvp_debugger.py

# 5. 启动问答 API（供 JMeter 压测）
uvicorn 研发.src.api_mvp:app --port 8002
```

## 验收指标（实测）

| 指标 | 实测值 | 说明 |
|---|---|---|
| 单测通过率 | 10/10 | `测试/test_results.json` |
| 纯向量检索 Hit@3 | **55.56%** | 固定 500 字切块 + Dense-only |
| 黄金集规模 | 90 条 | 案例 / 参数核验 / 备件库存 |
| 缺陷分布 | CODE_DRIFT 14 / CHUNK_BROKEN 8 / NO_ACTION 18 | 对齐三类缺陷 |
| 端到端时延 | p95 ≈ 20ms（16 并发，Mock LLM） | JMeter 同口径 |

> 说明：本机采用确定性哈希向量（离线可跑），基线低于教材参考值 78%，
> 说明固定切块 + 弱语义向量在本知识库上的缺陷更为严重；工单03 的锚点/
> 混合检索将显著修复（见工单05 实测）。

## 环境
- 已使用 `D:\an\envs\rag`（Python 3.10，含 fastapi/langgraph/sentence-transformers/jieba/rank_bm25/matplotlib）。
- 生产态切换真实 BGE 向量与 Qwen/DeepSeek：设置 `FARMIND_EMBED_BACKEND=bge`、`FARMIND_MOCK=0`、`FARMIND_LLM_BASE_URL=...`。
