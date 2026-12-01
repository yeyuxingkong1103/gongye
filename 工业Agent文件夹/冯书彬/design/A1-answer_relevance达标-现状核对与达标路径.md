# A1（T07）answer_relevance 达标 — 现状核对与达标路径

> 编制时间：2026-12-01（GMT+8）
> 触发：用户「从A类开始做」→ 按剩余任务清单编号顺序从 **T07（A1）** 起步，逐项执行、每项暂停。
> 性质：本项交付为「现状核对 + 真实基线 + 达标路径」，**A1 达标本身未闭环**（原因见第五节）。

## 一、定位与结论

工单05 要求 RAG 三指标（context_recall / faithfulness / answer_relevance）以 **Ragas 生产口径 ≥0.90** 达标。当前真实状态：

- **A1 未达标、未闭环**。本轮真实复跑代理口径 `answer_relevance = 0.6493`（100 条 RAG 轨道样本），低于生产目标 0.90，缺口 **0.2507**；
- `wo5_gate_result.json` 的 `verdict=PASS` 是**代理口径**（校准阈值 0.60）通过，**不能**等同 A1 达标，不可作生产上线依据。

## 二、真实基线（本轮复跑实测，未沿用历史文档）

| 项 | 实测值 |
|---|---|
| 评测样本 | 100 条（`source=WO2_BASELINE` 轨道） |
| context_recall | 0.9298（目标 0.90，达标 +0.0298） |
| faithfulness | 1.0000（目标 0.95，达标 +0.0500；负向对照 detector_effective=true） |
| **answer_relevance** | **0.6493**（生产目标 0.90，缺口 0.2507） |
| 代理阈值（RAG_PROXY_TARGETS） | 0.60（当前值高于它，故代理门禁 PASS） |
| hit_at_3 | 0.96 |
| 失败样本 | 11 条（已入 Badcase 归因） |
| 检索配置指纹 | `v2.2-domain-anchor@d3e98e14(core_docs=6)` |
| 结果文件 | `test/data/wo5_rag_eval.json`（复跑后 SHA256 前16位 `f14add96565f6bda`；与上一版**仅 `latency_ms` 不同**，指标/failures/overall 完全一致） |

## 三、现有实现剖析（为什么代理值不能冒充 Ragas 值）

`coding/wo5_eval_rag.py::RagMetrics.answer_relevance`（第 92–98 行）的真实算法：

> 提取问题主题字符 bigram（剔除疑问套话与纯字母数字碎片），计算其在**召回上下文**中的覆盖率 —— 即「切题度代理」，衡量的是**检索侧相关性**。

Ragas 生产口径的 `answer_relevance` 是：由 LLM 基于答案**反向生成候选问题**、再计算候选问题与原问题的嵌入相似度均值 —— 衡量的是**回答与问题的语义贴合度**。

两者对象不同（检索上下文 vs 模型回答）、方法不同（字符 bigram 覆盖 vs LLM 生成+嵌入相似度），**数值不可互相换算、互为替代**。且当前回答由确定性模板生成（无真实 LLM），即使套用 Ragas 公式也无真实语义可评。

## 四、阈值双轨制（既有设计，本轮核实）

`coding/wo5_config.py:96–102`：`RAG_TARGETS` 生产目标 0.90；`RAG_PROXY_TARGETS` 代理校准阈值 0.60；注释已声明「切换真实评测器后须重新校准」。本轮未改动该文件。

## 五、达标路径与资源前置（本轮只设计，不实现、不造假）

### 5.1 可插拔评测器契约（示意签名，本轮不写实现）

```python
class RagasBackend:            # 契约示意：真实接入时按此实现并通过门禁回归
    def __init__(self, llm_base_url: str, embedding_model: str): ...
    def eval_sample(self, row: dict) -> dict:
        """返回 {"context_recall","faithfulness","answer_relevance"} 真实 Ragas 分值。"""

# 配置开关（规划）：WO5_EVAL_BACKEND = proxy | ragas
# ragas 模式须同时重校准 RAG_PROXY_TARGETS → 生产阈值，并重跑全量回归与门禁
```

### 5.2 达标所需资源（逐项）

| 资源 | 用途 | 本机实测状态 |
|---|---|---|
| `ragas` + `datasets` 包 | 生产口径三指标计算 | **缺失** |
| 嵌入模型（如 bge-m3 / text-embedding-v3） | answer_relevance 相似度 | 缺失 |
| LLM 评判器 | Ragas 生成候选问题 / 忠实度判定 | `DASHSCOPE_API_KEY` 已设置但**未验证、未调用**（外部付费服务，须你授权） |
| 模板回答 → 真实 LLM 回答 | Ragas 评的是模型回答，模板拼接文本无语义可评 | 现为确定性模板 |
| GPU（可选，本地嵌入） | RTX 4060 Laptop 8GB 实测可用 | ✅ 可用 |
| Docker daemon（可选，本地起服务） | 实测未运行 | ❌ |

## 六、本机资源实测边界（2026-12-01 真实探测）

- Python 默认环境与 workbuddy 环境：`ragas / deepeval / langfuse / pymilvus / neo4j / openai / torch / vllm / transformers` **全部缺失**；
- GPU：`NVIDIA GeForce RTX 4060 Laptop GPU` 可用；
- Docker daemon 未运行（`docker info` 连接失败；D3 时可用的是 `docker compose config`，它不需要 daemon）；
- 本地项目 remote 为空、无 `.github/workflows`（A6 相关现状）。

## 七、Q1/Q2 已授权执行结果（2026-12-01 10:2x，用户「Q1 和 Q2 都授权，先最小验证 key 再装 Ragas」）

### 7.1 最小验证 key（先行，零/极小消耗）

| 探测项 | 真实结果 | 判定 |
|---|---|---|
| `GET /models` | HTTP 200，192 个模型（含 `qwen3.7-text-embedding-flash` 等嵌入模型） | ✅ 可用 |
| `POST /chat/completions`（max_tokens=1） | **HTTP 400，`Arrearage`**（Access denied… overdue-payment，账户欠费） | ❌ 不可用 |
| `POST /embeddings`（单条） | HTTP 200，dim 1024，17 tokens | ✅ 可用 |
| 综合判定 | `EMBEDDING_ONLY`：key 真实有效，但 LLM 对话被账户欠费阻断 | — |

### 7.2 安装 Ragas（Q1）

- 独立 venv `.venv_eval`（已加入 `.gitignore`，不污染系统环境）：**ragas 0.4.4** + datasets 5.2.0 + langchain 1.5.2 + langchain-openai 1.8.5 + openai 3.61.0（Python 3.13.14），安装 RC=0，真实导入验证通过。

### 7.3 Ragas 真实冒烟（1 条，`test/a1_ragas_eval.py --limit 1`）

- LLM/嵌入包装器构造成功 → Ragas 内部真实调用 LLM 报 `OpenAIInvalidRequestError(400 …overdue-payment)` → `answer_relevancy = None`（**null 表示未出数，不填任何默认值**），`verdict=LLM_UNAVAILABLE`；
- 结论：**A1 生产口径仍不可达，唯一卡点 = 百炼账户欠费**；代码、环境、端点、嵌入全部就绪。

### 7.4 新增交付

`test/a1_key_probe.py`（131 行）、`test/a1_ragas_eval.py`（190 行，账户恢复后去掉 `--limit` 即跑全量 100 条）、`test/a1_q12_shots.py`（152 行）；证据 `test/data/a1_key_probe.json / a1_ragas_eval.json / a1_q12_shots.json`；截图 116–117（逐张复核）。

### 7.5 新的待决策（本项再次暂停点）

| 编号 | 事项 |
|---|---|
| R1 | 给百炼账户充值 / 解除欠费后，我直接跑全量真实 Ragas（零代码改动） |
| R2 | 提供其他 OpenAI 兼容 key：设 `A1_BASE_URL / A1_LLM_MODEL` 环境变量即可切换，零代码改动 |
| R3 | 暂接受：A1 按「环境就绪 + 待账户」挂起，转 **T08（A2 真实推理栈重测）** |

## 八、诚实声明

- 本文档全部数值来自 2026-12-01 本机真实复跑与运行时探测，未沿用旧判断；
- 未安装 Ragas、未调用任何真实 LLM、未生成任何「达标」结论、未写入任何伪造数值；
- A1 状态：**未达标、未闭环**；证据：`test/A1测试与验证结果.md`、`test/data/a1_screenshots.json`、截图 113–115。
