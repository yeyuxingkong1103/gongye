# 工单03-1：工业多模态知识工程与产业知识资产构建

| 子目录 | 交付内容 | 对应工单要求 |
|---|---|---|
| 1-设计 | README.md | 解析→锚点分块→元数据打标→入库设计 |
| 2-研发 | kb/ 全部源码（parser/chunker/embedder/vector_store/graph/pipeline） | 多模态解析、锚点分块、向量库与图谱构建 |
| 3-测试 | parse_stats.json、parse_errors.jsonl、build_summary.json、graph_stats.json | 解析与入库统计、错误清单 |
| 4-优化 | chunks_fixed.jsonl、chunks_anchor.jsonl、chunks_parent_child.jsonl | 三种分块策略对比 |
| 5-部署 | README.md | 知识库重建命令 |

## 补充交付（按用户要求）
- 2-研发/frontend/：本工单独立前端页面（PC/PAD/手机自适应）
- 5-部署/：一键启动环境.bat、一键启动前后端.bat、一键关闭前后端.bat
- 3-测试/截图/：本工单测试截图（PC 端 + 手机端，已命名）

