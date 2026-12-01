# 03-2 工业混合检索与知识图谱增强引擎

把 03-1 交付的知识快照（462 子块 / 347 父块 / 299 节点图谱 / 123 题 Golden Set）升级为
可解释、可评测、可部署的工业诊断检索服务。

## 1. 解决什么问题

| 03-1 基线痛点 | 03-2 做法 |
| --- | --- |
| 固定切块 + 纯向量，政策条款题 Hit@3 仅 0% | 黑话改写 + BM25 精确召回，政策题补足关键词 |
| 备件、设备型号靠语义近似，易被同表其他行挤占 | 实体编码精确加权 + ItemAlign 主键对齐特征 |
| 同一知识有 repo 原稿与生成的 docx/pdf 副本 | Authority 来源权威度，repo 原稿压过副本 |
| 跨页 PDF 与原文互相挤占 Top-K | 七维精排替代单一余弦相似度 |
| Prompt 冗长、上下文不裁剪 | 模板 420→360 token + 上下文压缩到 320 字/块 |

## 2. 目录结构

```
retrieval_engine/
├── config.py            # 参数、权重、目标值
├── models.py            # 查询上下文 / 命中 / 诊断结果
├── data.py              # 知识快照加载 + 图谱索引
├── rewrite/             # 黑话词典、注入过滤、Query 改写
├── index/               # Dense（哈希向量）与 BM25
├── fusion.py            # RRF 融合
├── graph_boost.py       # 图谱 1~2 跳扩展召回
├── rerank.py            # 七维精排
├── pipeline.py          # 三路并发召回
├── diagnosis.py         # 答案编排与 Token 计量
├── cache.py             # TTL + LRU 查询缓存（Redis 可选）
├── engine.py            # 端到端编排
├── api/app.py           # FastAPI 接口
├── web/index.html       # 演示控制台
└── eval/                # 判定、指标、评测、Badcase
```

## 3. 快速开始

```bash
pip install -r requirements.txt
python run_eval.py                 # 离线评测，产物在 data/output/
python run.py --port 8032          # 启动演示服务
python cli.py query "行车一送就跳怎么处理"
python -m unittest discover -s tests -v
```

## 4. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查与索引规模 |
| POST | `/api/query` | 端到端诊断（改写 + 召回 + 精排 + 答案） |
| POST | `/api/rewrite` | 只观察改写结果 |
| GET | `/api/retrieve?q=` | 只召回，返回七维特征 |
| GET | `/api/metrics` | 离线评测指标 |
| GET | `/api/badcase` | Badcase 复盘清单 |
| GET | `/api/reports` | 改写回归与注入拦截报告 |
| GET | `/api/cache` | 缓存运行态与基准 |

## 5. 数据来源

`data/kb/` 直接消费 03-1 的 `v0.1-03-1` 快照：children.jsonl、parents.json、fixed_chunks.jsonl、
golden_set.json、graph.json、items.jsonl、source_manifest.json，保证两批工单口径一致、可追溯。

## 6. 评测口径

- 命中判定与 03-1 一致：优先 item_id，其次案例号 + 处理方案，最后关键词 + 文档；
- 基线与增强使用同一 Golden Set（123 题）与同一 Token 近似口径；
- 所有指标来自 `python run_eval.py` 的真实运行，落盘在 `data/output/`。
