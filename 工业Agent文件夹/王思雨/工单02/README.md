# 工单02：MVP + 验证型工单（最小运行闭环搭建与测试）

| 子目录 | 交付内容 | 对应工单要求 |
|---|---|---|
| 1-设计 | README.md（MVP 最小闭环设计） | 离线建库 + 在线问答两条链路、通用 RAG 基线技术栈 |
| 2-研发 | app_mvp_debugger.py、baseline.yaml、kb/chunker.py、embedder.py、vector_store.py | Streamlit 白盒调试台、固定切块、BGE 向量、HNSW |
| 3-测试 | golden_test_set.jsonl、badcases_baseline.jsonl、per_query_baseline.jsonl、badcases_pool.jsonl | 117 条黄金集、≥20 条三大缺陷抓包、基线 Hit@3=77.78% |
| 4-优化 | README.md | 基线阶段不优化，输出缺陷清单供工单03 |
| 5-部署 | README.md | Streamlit 启动方式 |

## 补充交付（按用户要求）
- 2-研发/frontend/：本工单独立前端页面（PC/PAD/手机自适应）
- 5-部署/：一键启动环境.bat、一键启动前后端.bat、一键关闭前后端.bat
- 3-测试/截图/：本工单测试截图（PC 端 + 手机端，已命名）

