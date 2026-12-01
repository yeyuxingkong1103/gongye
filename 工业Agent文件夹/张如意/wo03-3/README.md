# 工单03-3 · 工业设备故障智能诊断Agent

**能力一句话**：LangGraph 等价状态机驱动的诊断 Agent，融合 RAG/图谱/MOCK-SCADA 多源证据，输出带 LOTO 安全门禁与可解释置信度的六字段 JSON，低置信度自动转人工并可 Checkpoint 恢复。

## 降级清单（一句话版）
LangGraph 依赖冲突→等价状态机；无 Redis/MongoDB/MySQL→内存 Checkpointer；无 Outlines/LLMLingua→Schema 校验器+简单截断；无真实 SCADA→全 MOCK 标注；多 Agent 已补做（Supervisor+诊断/备件/派工，2 次 Handoff，见 `src/multi_agent.py`）；LoRA 微调为进阶选做未做；仅 1 条 DeepSeek 真调演示，批量评测走确定性逻辑。

## 目录
```
wo03-3/
├── api.py                       # META + router(/api/wo03-3/*) + chat_turn
├── src/
│   ├── state.py                 # 强类型 State + 数据分级常量
│   ├── safety.py                # 红线十条 / LOTO 门禁 / 注入防护
│   ├── scada.py                 # 超时5s→重试≤2→降级 + 并发
│   ├── confidence.py            # 证据融合 + 加权置信度
│   ├── schema.py                # 六字段 JSON Schema 严格校验
│   ├── cost.py                  # Token/成本/Prompt 压缩
│   └── workflow.py              # 状态机 + Checkpointer + interrupt/resume + Trace
├── tests/test_wo03-3_agent.py   # 14 项真实断言（0 skip/xfail）
├── docs/01-设计与实现.md         # 8 章
├── docs/02-测试结果.md           # 真实 pytest 输出 + 诚实清单
└── data/artifacts/wo03-3_*.json  # 诊断/置信度/安全/注入/成本/Trace 产物
```

## 跑测
```bash
cd "D:/实训一/工单/人工智能NLP-工业设备故障智能诊断与工单管理Agent/人工智能NLP-工业设备故障智能诊断与工单管理Agent/delivery"
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" -m pytest wo03-3/tests -q --basetemp=pytest_tmp/wo03-3
# 14 passed, 1 warning in 2.82s
```

## 实测要点
- Schema 合规率 **1.0**（3 样例 × 6 字段）；注入用例 **6**、成功率 **0**。
- 置信度 **0.8829 / 0.7124 / 0.71**，<0.75 的 2 条全部转人工。
- Checkpoint 中断→`resume()` 恢复成功（status=completed，审核写回 State）。
- SCADA 超时治理：attempts=3、降级 evidence_level=D、data_status=MOCK。
- Prompt 压缩 902→412 tokens（-54.32%），保留 LOTO 与故障码。

## 接口
- `POST /api/wo03-3/diagnose` — 诊断
- `POST /api/wo03-3/resume` — 人工审核后恢复
- `GET  /api/wo03-3/state` — Checkpoint 状态
- `GET  /api/wo03-3/safety` — 红线与 LOTO 拦截演示
- `POST /api/wo03-3/inject` — 注入用例与成功率
- `GET  /api/wo03-3/analysis` — 批量评测汇总
- `POST /api/wo03-3/chat` — 平台统一对话（`chat_turn`）

## 2026-12-01 补强

- **多 Agent**：`src/multi_agent.py`（Supervisor + 诊断/备件/派工 3 Agent，结构化 Handoff，最大 8 次），
  ERR04 案例 2 次交接且上下文完整；低置信不派工；备件短缺与派工冲突由 Supervisor 仲裁。
- **架构选型**：同一组 10 条问题对比单体 vs 多 Agent（诊断准确率相同；任务闭环率 0→0.6；
  平均 Handoff 1.6；Token 开销 +247%），见 `wo03-3_architecture_comparison.json` 与 `docs/02-测试结果.md`。
- **版本矩阵**：`MODEL_PROMPT_MATRIX.md`（P1/P2 版本、评测结果、回滚命令）。
- **测试**：14 → 17 passed。
