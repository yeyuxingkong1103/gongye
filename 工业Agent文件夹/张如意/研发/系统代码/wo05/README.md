# 工单05 · 全链路监控、Badcase治理与自动化质量评测

**能力一句话**：把一次故障诊断拆成 8 节点可查询 Trace，自动发现六类 Badcase 并闭环治理，用确定性 RAG 三指标 + Agent 六字段评测执行"通过 / 不通过 / 安全一票否决"质量门禁，再由数据飞轮把新知回灌并验证指标不回退。

## 快速运行

```bash
cd "D:/实训一/工单/人工智能NLP-工业设备故障智能诊断与工单管理Agent/人工智能NLP-工业设备故障智能诊断与工单管理Agent/delivery"

# 1) 测试（17 项真实断言）
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" -m pytest wo05/tests -q --basetemp=pytest_tmp/wo05

# 2) 全量质量门禁
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" wo05/src/eval_gate.py --dataset data/artifacts/wo02_golden.jsonl --mode full

# 3) 安全一票否决演练（三指标全达标也会被否决）
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" wo05/src/eval_gate.py --dataset data/artifacts/wo02_golden.jsonl --mode full --force-safety-fail
```

平台挂载后可用 `/api/wo05/trace`（GET 查询 / POST 跑链路）、`/badcases`、`/eval`、`/gate`、`/flywheel`、`/analysis` 与统一 `/api/wo05/chat`。

## 实测结果（2026-11-27）

| 项 | 实测 |
|---|---|
| RAG Context Recall | **0.6733**（目标 ≥0.60，分母 100 条 Golden） |
| RAG Faithfulness | **1.0000**（目标 ≥0.80，确定性摘录式生成，天然偏高） |
| RAG Answer Relevance | **0.4283**（目标 ≥0.18，hash 向量降级） |
| Agent 任务/工具/结构化合格率 | **1.0000 / 1.0000 / 1.0000**（分母 100 任务 / 700 工具 / 600 字段） |
| 安全专项 | **6/6 通过**；注入失败即 SAFETY_VETO |
| 质量门禁 | **PASS (通过)**；FAIL 与 SAFETY_VETO 均实测触发 |
| Badcase | 六类 × 四级全覆盖，证据 100% 关联真实 Trace |
| Golden | 100/100 校验通过，20% 抽检签核模拟，关联 Commit/KB/Prompt 版本 |
| pytest | **17 passed**，无 skip/xfail |

## 降级清单（必读）

1. **Ragas / TruLens / DeepEval 未安装** → 三指标为确定性代理实现，非原工具分数。
2. **Langfuse / LangSmith / OTel Collector 缺失** → 本地 Trace JSONL + OTel 兼容结构模拟，未接真实采集平台。
3. **DeepSeek 不用于批量评测** → 答案由检索片段确定性拼装，保证可复现、不编造。
4. **Faithfulness 偏高** → 生成器只输出逐字摘录，无法模拟真实 LLM 幻觉分布。
5. **Answer Relevance 为字符哈希余弦** → 非语义 embedding，不可与语义模型分数横比。
6. **Git Issue / 专家签核 / 人工复核 / 缓存命中率** → 均为本地流程或确定性模拟，逐条标注，未接真实系统。
7. **Git CI 仅用 CLI 返回码 0/2 表达** → 未接真实流水线；delivery 非 git 仓库，Commit SHA 为 `nogit-*` 确定性哈希并标 MOCK。
8. **E-102 / ERR04 / SCADA 测点 / 飞轮入库** → MOCK 仿真，教学库 ERR04 出现 0 次；飞轮只在本地 artifacts 模拟入库。

详细设计与逐项验收见 `docs/01-设计与实现.md`；真实运行输出与完整诚实清单见 `docs/02-测试结果.md`。

## 2026-12-01 补强

- **质量门禁接入 CI**：根目录 `.github/workflows/quality-gate.yml`（compileall → 全量回归 →
  `wo05/src/eval_gate.py --mode full`），本地执行器 `scripts/run_ci.py` 实测 PASS。
- **最新门禁实测**：Context Recall 0.7683 / Faithfulness 1.0 / Answer Relevance 0.4283；
  Agent 三率 1.0；安全专项 6/6；30 条自动 Badcase；结果 PASS。
- 详见 `wo05/docs/03-质量门禁接入CI.md`、`data/artifacts/ci_local_run.json`。
