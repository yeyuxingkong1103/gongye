# 工单03-3 研发模块说明

> 诊断 Agent 核心代码。全部 class 封装、详细中文注释、每个 .py < 300 行。

---

## 一、模块清单

| 文件 | 核心类 | 职责 | 对应任务 |
|---|---|---|---|
| `agent_state.py` | `AgentState`(TypedDict)、`StateKeys` | 强类型状态（12+ 字段）、初始状态工厂 | 任务1 State |
| `diagnosis_nodes.py` | `DiagnosisNodes` | 11 个诊断节点（输入/黑话/检索/图谱/SCADA/融合/推理/置信度/安全/审核/输出） | 任务1/2/3/5 |
| `diagnosis_graph.py` | `DiagnosisGraph`、`GraphConfig` | LangGraph StateGraph 编排、Checkpoint 断点恢复、步数/工具上限 | 任务1 |
| `safety_guard.py` | `SafetyGuard`、`SafetyConfig` | 注入检测、输入隔离、安规校验、风险分级 | 任务5 |
| `confidence.py` | `ConfidenceEvaluator`、`ConfidenceConfig` | 多维置信度、MOCK 降权、低置信转人工 | 任务4 |
| `scada_tool.py` | `ScadaClient`、`ScadaConfig`、`PointReading` | SCADA 超时-重试-降级链、async 并发 | 任务2 |
| `memory_cost.py` | `MemoryStore`、`SemanticCache`、`CostTracker` | 三层记忆、语义缓存、成本报表 | 任务7 |
| `diagnosis_api.py` | FastAPI app | 4 个 HTTP 接口 | 接口文档 |

---

## 二、运行方式

```bash
cd 02_研发
# 1) 直接跑一次诊断（命令行演示）
python -c "import asyncio; from diagnosis_graph import get_diagnosis_graph; r=asyncio.run(get_diagnosis_graph().run('主起升汇川变频器跳红灯报04，设备启动不了','EQ-PORT-CRANE-03')); print(r['result'])"

# 2) 启动 API 服务
python diagnosis_api.py
# 或
uvicorn diagnosis_api:app --reload

# 3) 调用接口
curl -X POST http://127.0.0.1:8000/api/diagnosis -H "Content-Type: application/json" \
  -d '{"query":"主起升汇川变频器跳红灯报04，设备启动不了","device_id":"EQ-PORT-CRANE-03"}'
```

---

## 三、关键设计说明

1. **安全红线**：`SafetyGuard.full_check()` 同时做注入检测 + LOTO 校验；维修步骤首步必须是安全警告，否则 `passed=False`。
2. **MOCK 诚实标注**：所有 SCADA 测点 `data_status=MOCK`，置信度对 MOCK 数据封顶 0.88，绝不伪装真实采集。
3. **断点恢复**：`DiagnosisGraph` 每执行一步写一次 Checkpoint，`get_session()` 可查状态，`run(resume=True)` 从断点续跑。
4. **执行上限**：MAX_STEPS=20、MAX_TOOL_CALLS=15，超限强制 `need_review=True`（P1-12）。
5. **LangGraph 可选**：环境有 langgraph 时用真实 StateGraph 构建；无则降级为等价的顺序执行器，保证离线可跑。

---

## 四、依赖

- 必需：`fastapi`, `uvicorn`, `pydantic`（API）；核心诊断类仅用 Python 标准库。
- 可选：`langgraph`（有则用真实 StateGraph）。
