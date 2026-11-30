# MVP 运行指南（部署）

> 环境：Windows + Anaconda。所有命令在项目根目录 `C:/Users/92842/Desktop/人工智能NLP-工业设备故障智能诊断与工单管理Agent` 下执行。
> 解释器：`C:/Users/92842/anaconda3/python.exe`（base 环境已验证可用；rag 环境的 transformers 安装损坏，不要用）。

## 一、环境要求

| 依赖 | 版本/说明 | 状态 |
|---|---|---|
| Python + numpy + sentence-transformers | base 环境自带 | ✅（tokenizers 已降到 0.22.2 以兼容 ST 2.7.0） |
| streamlit | ≥1.30（base 环境已装） | ✅ |
| 嵌入模型 | BAAI/bge-large-zh-v1.5（1.3GB，首选）/ bge-small-zh-v1.5（已缓存，降级用） | ✅ hf-mirror 已下载缓存 |
| 生成模型（可选） | OpenAI 兼容接口（Ollama/vLLM/DeepSeek） | 未配置时走抽取式兜底 |

**依赖变更留痕**（只动了 tokenizers 一个包）：base 环境 `tokenizers 0.23.3 → 0.22.2`（sentence-transformers 2.7.0 要求 <=0.23.0，对 transformers 4.57.6 无影响，已验证共存）。

## 二、运行步骤（逐步打勾）

```bash
# 步骤 1：离线建库（挂载 17+ 文档 → 225 Chunks → 向量化 → 落盘 研发/mvp_index/）
C:/Users/92842/anaconda3/python.exe 研发/mvp_ingest.py
# ✅ 完成标记：打印"建库完成"，index.meta.json 记录实际模型与维度

# 步骤 2：生成黄金测试集（100 条，40/30/30 配比自动校验）
C:/Users/92842/anaconda3/python.exe 测试/build_golden_testset.py
# ✅ 完成标记：测试/黄金测试集.jsonl 生成 + expected_doc 存在性校验通过

# 步骤 3：批量评测（Hit@3 基线 + 缺陷归类 + Badcase 留痕）
C:/Users/92842/anaconda3/python.exe 测试/eval_mvp_pipeline.py
# ✅ 完成标记：测试/eval_report.json + badcases_pool.jsonl（≥20 条）

# 步骤 4：白盒调试工作台
C:/Users/92842/anaconda3/python.exe -m streamlit run 研发/app_mvp_debugger.py
# ✅ 完成标记：浏览器自动打开，左侧问答/右侧 Top-3 卡片/🚩打标可用
```

## 三、接入真实生成模型（可选）

```bash
# Ollama 本地示例（Qwen2.5-14B）
set MVP_LLM_BASE_URL=http://localhost:11434/v1
set MVP_LLM_MODEL=qwen2.5:14b
# 远端 vLLM/DeepSeek 兼容示例
set MVP_LLM_BASE_URL=https://api.deepseek.com/v1
set MVP_LLM_API_KEY=sk-xxx
```

不配置时回答为"抽取式兜底"（拼接召回原文+来源），链路不断，验收以检索 Hit@3 为准。

## 四、嵌入模型口径说明

- 方案指定 bge-large-zh-v1.5（1024 维）。代码三级降级保证离线可跑通：
  1. `bge-large-zh-v1.5`（本机缓存已就位 → 正常情况下直接命中）；
  2. `bge-small-zh-v1.5`（512 维，缓存兜底）；
  3. 字符 n-gram 哈希（512 维，最后兜底）。
- 实际加载口径写入 `研发/mvp_index/index.meta.json`，评测报告同口径落盘，可追溯。
- 强制联网下载：设 `MVP_ALLOW_DOWNLOAD=1`。

## 五、验收清单（对齐验收矩阵）

| # | 验收项 | 口径 | 状态 |
|---|---|---|---|
| 1 | 链路连通性（PoC） | 自然语言提问出建议 + 溯源 | ⬜ |
| 2 | 端到端时延 ≤8s | 白盒观测 total_ms | ⬜ |
| 3 | Hit@3 落在 78%±2% 区间 | eval_report.json | ⬜ |
| 4 | ≥20 个完整上下文 Badcase | badcases_pool.jsonl | ⬜ |
| 5 | 三大缺陷归类齐全 | CODE_DRIFT/CHUNK_BROKEN/NO_ACTION | ⬜ |
| 6 | 工作台 5 个预设 Badcase 可复现 | app_mvp_debugger.py | ⬜ |
| 7 | 打标留痕写入 badcases_pool.jsonl | 同上 | ⬜ |

## 六、常见问题

| 现象 | 处理 |
|---|---|
| 加载模型报 JSONDecodeError | HF 缓存空壳文件（0 字节），删除 `~/.cache/huggingface/hub/models--BAAI--bge-*` 后用 hf-mirror 重新下载 |
| 卡在联网校验 | 代码默认 HF_HUB_OFFLINE=1；确需下载设 MVP_ALLOW_DOWNLOAD=1 |
| rag 环境报 GenerationMixin ImportError | rag 环境 transformers 安装损坏（混入 5.x 文件），本 MVP 用 base 环境 |
| streamlit 与 fastapi 冲突 | rag 环境不要装新 streamlit（会升 anyio/starlette 破坏 fastapi 0.104.1） |
