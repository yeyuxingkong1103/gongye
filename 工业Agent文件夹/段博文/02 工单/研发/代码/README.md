# 工单02 MVP 代码说明

## 一、目录结构

```
研发/代码/
├── app_mvp_debugger.py            # Streamlit 白盒调试工作台
├── requirements.txt
├── src/mvp_rag/
│   ├── __init__.py
│   ├── config.py                  # 全局参数（500/50、Top-3、1024 维、HNSW）
│   ├── loader.py                  # TextLoader：通用文本读取
│   ├── chunker.py                 # RecursiveCharacterTextSplitter：固定切块
│   ├── embedder.py                # bge / LSA / hashing 三种嵌入后端
│   ├── vector_store.py            # HNSW + 余弦检索、持久化
│   ├── generator.py               # 工单指定 Prompt + API/离线生成
│   ├── pipeline.py                # 全链路编排与 White-box 留痕
│   └── token_utils.py             # Token 估算与计时
├── scripts/
│   ├── build_index.py             # 建库
│   ├── gen_golden_set.py          # 生成 100 条黄金测试集
│   ├── eval_mvp_pipeline.py       # 异步批量评测 + 缺陷归类
│   ├── export_badcases.py         # Badcase 池导出
│   └── load_test.py               # 并发压测
├── tests/test_mvp_rag.py          # 11 个单元测试
└── data/
    ├── knowledge_base/            # 8 目录 17 份 Markdown（工单01 盘点口径）
    ├── golden_qa_v1.jsonl         # 100 条测试集
    ├── badcases_pool.jsonl        # 23 条缺陷池
    ├── index/                     # HNSW 索引与切片元数据
    └── eval_results/              # 评测原始结果与汇总
```

## 二、快速开始

```bash
pip install -r requirements.txt

# 建库
python scripts/build_index.py --rebuild

# 启动白盒工作台（浏览器打开 http://127.0.0.1:18501）
python -m streamlit run app_mvp_debugger.py --server.port 18501

# 评测 / 导出 / 压测
python scripts/eval_mvp_pipeline.py
python scripts/export_badcases.py
python scripts/load_test.py
python -m pytest tests -q
```

## 三、关键参数（与工单要求一致，勿随意修改）

| 参数 | 值 | 位置 |
|---|---|---|
| chunk_size / overlap | 500 / 50 | `config.py` |
| 向量维度 | 1024 | `config.py` |
| Top-K | 3 | `config.py` |
| 索引 / 度量 | HNSW / cosine | `vector_store.py` |
| Prompt | 工单原文模板 | `generator.py::PROMPT_TEMPLATE` |

## 四、环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `MVP_EMBED_BACKEND` | `lsa` | `bge`（需模型文件）/ `lsa`（离线语义）/ `hashing`（离线哈希） |
| `MVP_LLM_MODE` | `offline` | `api` 时调用 OpenAI 兼容接口 |
| `MVP_LLM_BASE_URL` / `MVP_LLM_API_KEY` / `MVP_LLM_MODEL` | 空 | API 模式参数 |

## 五、已知限制

1. 本机无法访问 HuggingFace，默认使用 LSA 离线兜底嵌入（1024 维），语义能力弱于 bge，但接口与索引结构一致；
2. 离线模板生成器只做"片段抽取拼装"，不具备真正的推理能力，用于稳定复现基线；
3. MVP 无安全拦截、无结构化输出，禁止直接用于生产。
