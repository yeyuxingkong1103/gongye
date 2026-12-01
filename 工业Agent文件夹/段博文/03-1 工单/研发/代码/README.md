# 工业多模态知识工程平台（03-1）

从 8 大业务目录、5 种格式的原始资料，构建可检索、可追溯、可评测的工业知识资产。

## 快速开始

```bash
python -m pip install -r requirements.txt
python run.py                      # 全量流水线（约 10 秒）
python -m uvicorn kb_engine.api.app:app --port 8031
# 浏览器打开 http://127.0.0.1:8031
```

单元测试与验收：

```bash
python -m unittest discover -s tests -v
python "../测试/验收脚本/acceptance_check.py"
```

## 目录

```
kb_engine/
├── inventory.py          资产盘点（8 大目录 / SHA256 / 业务分类）
├── parsers/              MD / PDF / DOCX / XLSX / 图片解析（异步、超时、重试）
├── vision/               电气图纸元件与连线识别、OCR 适配
├── extract/              故障五元组、点检规则、备件、制度、设备抽取与清洗
├── chunking/             固定切块 / 语义锚点 / Parent-Child
├── embedding/            离线哈希向量（可切 BGE）
├── vector_store.py       本地 NumPy 向量库 + Milvus 适配器
├── graph/                图谱构建、Cypher 导出、本地邻域查询
├── eval/                 123 题 Golden Set 与 Hit@3 评测
├── quality.py            8 项质量门禁、复核闭环
├── pipeline.py           六段式编排
└── api/ + web/           FastAPI 与演示控制台

data/
├── source/               原始资产（repo / generated / drawings / images）
├── parsed/               JSON 文档、表格 CSV、图片切片、图纸识别
├── index/                三套策略的向量快照
├── graph/                graph.json / graph.cypher / 统计
└── quality/              台账、条目、评测、复核、清单、耗时

scripts/prepare_assets.py  生成多格式副本、跨页 PDF、矢量图纸与 OCR 旁车
tests/                     PyUnit 单元测试
```

## 关键配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `KB_STORE_MODE` | `local` | `local` 用 SQLite/JSON/进程缓存；`service` 用 MySQL/Mongo/Redis |
| `KB_MYSQL_DSN` | 空 | 例 `mysql+pymysql://user:pwd@host:3306/kb` |
| `KB_MONGO_URI` | 空 | 例 `mongodb://127.0.0.1:27017` |
| `KB_REDIS_URL` | 空 | 例 `redis://127.0.0.1:6379/0` |
| `KB_EMBEDDING_BACKEND` | `hash` | `hash` 离线；`bge` 需 sentence-transformers 与模型权重 |
| `KB_PARSE_CONCURRENCY` | `8` | 解析并发度 |
| `OCR_MODE` | `sidecar` | `sidecar` / `paddleocr` / `qwen-vl` |

## 产物约定

- 每份资产有 `asset_id` 与 `source_hash`，可按 ID 反查源文件；
- 每个知识条目有 `source_doc_id + source_anchor + evidence`；
- 每个 Chunk 有稳定 ID，`(chunk_id, version)` 幂等；
- 每次运行输出 `data/quality/manifest.json`，包含切块版本、评测结果与 Git Tag。
