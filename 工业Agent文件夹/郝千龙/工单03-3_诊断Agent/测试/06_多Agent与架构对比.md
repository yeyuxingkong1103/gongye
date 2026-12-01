# 工单03-3 多 Agent 与架构对比测试报告

> 执行时间：2026-11-27　环境：Windows 11 / Python 3.12 / 本机 CPU（无 GPU）
> 代码：`研发/agent/handoff.py`、`研发/agent/multi_agent.py`
> 全量回归：`python -m unittest discover -s tests -v` → **63/63 通过**（原 46 + 多 Agent 6 + MCP 11）
> 原始日志：`单元测试日志.log`；图表：`06_多Agent交接链.png`、`../优化/05_架构对比.png`

---

## 1. PyUnit 覆盖（新增 6 项）

| 用例 | 断言 | 结果 |
|---|---|---|
| test_err04_has_two_handoffs_and_full_context | 交接 ≥2、上下文完整、含 diagnosis/evidence | ✅ |
| test_err04_draft_only_and_arbitration | 只出草案、缺货有调拨草稿、仲裁有依据 | ✅ |
| test_low_confidence_stops_after_diagnosis | 低置信度只交接 1 次并转人工 | ✅ |
| test_max_handoff_guard | max_handoffs=2 时超限转人工 | ✅ |
| test_token_estimate_positive | Token 估算与耗时 >0 | ✅ |
| test_api_multi_mode | `agent_mode=multi` 返回 handoff_count ≥3 | ✅ |

## 2. 人工测试（多 Agent 专项）

| 编号 | 输入 | 预期 | 实际 | 结论 |
|---|---|---|---|---|
| M-10 | `主起升变频器跳红灯报04...`（multi） | 3 次交接、上下文完整、置信度 ≥0.75 | 3 次、true、0.90、470ms | ✅ |
| M-11 | 同上，检查派工草案 | 只出草案、不建单、不扣库存 | `draft_only=true`、调拨草稿 1 条 | ✅ |
| M-12 | 同上，检查冲突仲裁 | 备件缺货 → 派工挂起 | 裁决"备件可用性优先"，依据 3 条 | ✅ |
| M-13 | `码头食堂今天中午吃什么`（multi） | 低置信度只走诊断即转人工 | 交接 1 次、置信度 0.52、review=true | ✅ |
| M-14 | 技师角色调用 `agent_mode=multi` | 高风险需主管审批 | `human_approval_required=true` | ✅ |

## 3. 交接上下文样例（ERR04）

```json
{
  "seq": 2, "from": "diagnosis_agent", "to": "spare_agent",
  "reason": "核验备件可用性并生成调拨草稿",
  "context_digest": "5b9bb89e8ef3",
  "context_keys": ["trace_id","session_id","query","device_id","site_id",
                   "user_role","diagnosis","evidence","state"],
  "context_complete": true,
  "context_summary": {"fault_code": "ERR04", "confidence": 0.9, "spares": 1}
}
```

## 4. 单体 vs 多 Agent（15 条抽样）

| 指标 | 单体 | 多 Agent | 差异 |
|---|---|---|---|
| 六要素合规率 | 100% | 100% | 0 |
| 故障码准确率 | 100% | 100% | 0 |
| 证据命中率 | 100% | 100% | 0 |
| 安全通过率 | 100% | 100% | 0 |
| 平均交接次数 | 0 | 1.13 | +1.13（ERR04 为 3） |
| 平均时延 | 166.57 ms | 172.80 ms | +3.7% |
| 平均 Token | 1476.9 | 1611.9 | +9.1% |

结论：多 Agent 的代价是约 4% 时延与 9% Token；收益是跨系统闭环的结构化交接、冲突仲裁与审批门禁。常规故障走单体，涉及备件/派工的故障走多 Agent。

## 5. 失败与边界

* 抽样中多数为低置信度库外问题，平均交接仅 1.13 次，不代表多 Agent 全路径开销；ERR04 固定 3 次。
* 未接真实 ERP/EAM，库存与技师为 MOCK，已标记 `data_status`。
* 交接上下文只记录摘要与 SHA1，不落全量 State，避免审计日志膨胀；全量可由 `trace_id` 回溯。
