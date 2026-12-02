# 研发阶段 · 可运行系统代码

本目录是完整的可运行项目，源代码在 **`系统代码/`**。9 个工单模块、统一平台、知识库、测试与评测都在这里，路径保持原样。

## 快速运行（在 `研发/系统代码/` 下）

```bash
# 解释器
set PY=C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe

# 全量回归（9 个工单目录，121 项断言）
%PY% run_all_tests.py

# 统一平台（9 模块）
%PY% server/app.py                 # http://localhost:8000/

# 工单02 白盒（Streamlit，bge-large + Milvus + DeepSeek）
%PY% -m streamlit run app_mvp_debugger.py --server.port 8501

# 工单02 正式栈评测
%PY% wo02/src/eval_official.py

# 质量门禁
%PY% wo05/src/eval_gate.py --dataset data/artifacts/wo02_golden.jsonl --mode full
```

也可以直接使用 `../部署/启动前端/启动全部前端.bat` 一键启动三个前端。

## 模块结构

| 目录 | 内容 |
|---|---|
| `common/` | 配置、embedding、检索、LLM、Mock 工具、Trace |
| `server/ app.py` | 统一平台，自动挂载 9 个模块 |
| `web/` | 平台前端 |
| `wo01/` | 工单01 产业认知（交付物在 `../设计/`） |
| `wo02/` | MVP + 正式栈白盒（bge-large + Milvus HNSW） |
| `wo03-0/` | 15 动作端到端综合验收 |
| `wo03-1/` | 多模态知识工程、锚点切块、图谱、manifest/快照 |
| `wo03-2/` | 混合检索、图谱增强、配置化实验 |
| `wo03-3/` | 诊断 Agent、安全/注入防护、多 Agent |
| `wo03-4/` | 工单闭环、ERP/EAM、MCP stdio、契约、迁移 |
| `wo04/` | 私有化部署、多端、压测、Webhook |
| `wo05/` | Trace、Badcase、RAG/Agent 评测、质量门禁 |
| `data/` | 教学知识库、黄金集、评测产物 |
| `docs/` | 总验收报告与过程证据 |

## 技术栈

- Python 3.12 / FastAPI / Streamlit
- bge-large-zh-v1.5（1024 维，本地权重 `D:/zg6/bge-large-zh-v1.5`，1.24GB，SHA256 校验）
- Milvus Lite（HNSW/COSINE，147 chunks，落盘 `%USERPROFILE%\.wo02_vectordb\`）
- DeepSeek（真实调用，环境变量 `DEEPSEEK_API_KEY`）
- 其余外部系统（SCADA/ERP/EAM/MySQL/MongoDB/Redis/Neo4j）为 Mock/降级，逐条标注

## 测试状态

- 全量回归：**9/9 目录、121 项断言、0 skip/xfail**。
- 质量门禁：**PASS**（Context Recall 0.7683 / Faithfulness 1.0 / Relevance 0.4283；安全 6/6）。
- 工单02 正式栈：Hit@3 **0.78（78/100）**，严格 0.61（短码严格 37/40），失败 22%。

详见 `../测试/总验收报告/总验收报告.md`。
