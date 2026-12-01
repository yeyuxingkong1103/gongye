# 模型与 Prompt 矩阵

> 工单01 / 工单03-3 / 工单04：模型选型、各节点 Prompt、输入输出与安全约束。

## 1. 模型选型

| 用途 | 模型 | 部署方式 | 说明 |
|---|---|---|---|
| 诊断 Agent 生成（6 要素 JSON） | **DeepSeek-Flash** | 云端 API（`api.deepseek.com/v1`） | 用户指定。`app.yaml` `llm.provider: deepseek`，`DEEPSEEK_MODEL=deepseek-flash`。无密钥时自动降级确定性 `MockChatLLM`（离线演示/CI） |
| 向量嵌入 | BAAI/bge-large-zh-v1.5 | 本地（CPU/GPU） | 1024 维，`data/models/bge-large-zh-v1.5`。KB 构建 1262 向量 |
| 重排序 | BAAI/bge-reranker-large | 本地（CPU/GPU） | `data/models/bge-reranker-large`（2.1GB）。hybrid 检索质量跃升关键 |

### ⚠️ 偏离说明（vs 工单04 原始 vLLM 本地部署要求）

工单04 任务1 原要求私有化部署 **Qwen-72B + vLLM**（FP16/FP8/INT4 量化、中心-边缘协同）。本项目按用户明确指令改用 **DeepSeek Flash 云端 API** 作为 LLM 后端，以降低私有化 GPU 硬件门槛。偏离项：

- 本地不再部署 vLLM/Qwen 推理服务（`docker-compose.yml` 不含 vLLM 服务）。
- 模型量化对比（FP16/FP8/INT4）与中心-边缘任务分配 **暂未实测**，在 `docs/模型选型与推理加速对比.md` 中给出选型矩阵与适配建议。
- 检索侧（BGE 嵌入 + bge-reranker-large）仍为本地私有化部署，满足数据不出域。

## 2. Prompt 矩阵（Agent 各节点）

| 节点 | System Prompt 要点 | 输入 | 输出 | 安全/质量约束 |
|---|---|---|---|---|
| `classify_intent` | 意图分类器 | query | `{intent, intent_confidence}` | 4 类：diagnose/spare/greeting/other |
| `retrieve.rewrite` | 黑话映射 + 注入剥离 | query | 改写后 query | 剥离 prompt 注入；黑话→标准术语（`black_slang_map.yaml`） |
| `diagnose.llm_generate` | `diagnosis_system_prompt()`：**安全红线十条** + 6 要素 JSON Schema + few-shot(ERR04) + 证据硬约束 | query + top-3 证据 + SCADA + 图谱五元组 | 6 要素 JSON 诊断 | ① 严格基于证据 ② 维修首步必须 LOTO（一票否决）③ 证据不足降置信度转人工 ④ 高风险标注 |
| `diagnose.schema_validate` | — | LLM 输出 | `schema_ok` + 自愈重试 ≤3 | JSON Schema 校验失败 → 提示重生成，最多 3 次仍失败则 needs_human |
| `diagnose.loto_enforce` | — | 诊断 JSON | `loto_ok` | 首步非 LOTO → 强制置顶重写 |
| `diagnose.confidence_gate` | — | 诊断 | `needs_human` | 置信度 <0.75 **或** 高风险 → needs_human=True，不自动派工 |
| MVP `app_mvp_debugger` | 简单 Prompt（工单02 基线，无安全拦截） | query + top-3 块 | 自然语言回复 | 仅用于暴露通用 RAG 三大缺陷，不用于生产 |

## 3. 安全红线十条（写入 diagnose system prompt）

1. 严禁带电作业，维修前必须断电挂牌上锁（LOTO）并验明确无电压。
2. 严禁无票作业，高压作业必须办理工作票。
3. 严禁约时停送电。
4. 严禁擅自解除电气联锁与保护。
5. 雷雨天气严禁室外高压作业。
6. 未查明原因前严禁强行送电。
7. 消防通道与安全出口严禁封堵。
8. 严禁使用不合格或超期校验的工器具。
9. 高处作业必须系安全带。
10. 发现重大隐患立即停机并上报。

## 4. 配置映射

| 配置项 | 文件 | 关键值 |
|---|---|---|
| LLM provider/model | `configs/app.yaml` | provider: deepseek；`DEEPSEEK_MODEL=deepseek-flash` |
| 置信度门 | `configs/app.yaml` → `safety.min_confidence_auto_dispatch` | 0.75 |
| 语义缓存阈值 | `configs/app.yaml` → `cost.semantic_cache_threshold` | 0.97 |
| 检索目标 | `configs/retrieval/hybrid.yaml` → `metrics` | hybrid hit@3 ≥0.917；cost ↓≥0.15 |
| reranker 超时 | `configs/retrieval/hybrid.yaml` → `reranker.timeout` | 20s（CPU 8 对候选 ~9s；GPU 目标 3s，见部署手册偏离说明） |
