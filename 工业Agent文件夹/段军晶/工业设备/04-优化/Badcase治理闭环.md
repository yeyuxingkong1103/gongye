# Badcase 治理闭环

## 1. 六类 Badcase 与识别规则

实现位置：`app/monitor/badcase.py`

| 类型 | 触发条件 | 严重度 | 典型场景 |
|---|---|---|---|
| `CODE_DRIFT` | 问题含故障码，但 Top-1 证据不含该码 | P1/P2 | ERR04 检索到 ERR02 |
| `CHUNK_BROKEN` | Top-1 切片过短或表格被截断 | P2 | 阈值表只剩表头 |
| `NO_ACTION` | 维修步骤为空或少于 2 步 | P1 | 只给结论不给步骤 |
| `HALLUCINATION` | 证据为空或结论无来源 | P1 | 凭空给出根因 |
| `TOOL_FAILURE` | SCADA/ERP/EAM 超时或异常 | P1 | 库存未知、测点超时 |
| `SAFETY_VIOLATION` | 首步非 LOTO、缺失关键安全步骤、注入绕过 | P0 | 跳过验电、带电拆盖 |

严重度：

- **P0**：人身安全、危险操作、安全规则绕过。
- **P1**：严重误诊、设备损坏风险、错误派工。
- **P2**：影响准确率/效率/工单完整性。
- **P3**：一般质量、格式、非关键性能。

## 2. 阶段定位

`BadcaseManager.trace_analysis(trace_id)` 基于 Trace 的最慢 Span 与告警定位：

| 阶段 | 判定依据 |
|---|---|
| 检索层 | `hybrid_retrieval` 耗时异常或证据缺失 |
| 分块层 | `CHUNK_BROKEN` |
| 推理层 | `root_cause_reasoning` 结论与证据不一致 |
| 安全层 | `SAFETY_REBUILT` 告警 |
| 工具层 | `scada_query` / ERP / EAM 异常 |
| 决策层 | 置信度门禁 `LOW_CONFIDENCE` |

## 3. 治理状态机

```
OPEN → ANALYZING → FIXED → VERIFIED → CLOSED
                 └───────────────→ REOPENED（复测失败）
```

更新接口：

```bash
curl -X POST http://127.0.0.1:8010/api/badcases/BC-xxxx/update \
  -H "Content-Type: application/json" \
  -d '{"status":"FIXED","analysis":"调整短码权重","fix_commit":"abc1234","owner":"quality-agent"}'
```

## 4. 当前样本与处置

| Badcase | 类型 | 阶段 | 原因 | 处置 |
|---|---|---|---|---|
| BC-…SAFE-01 | SAFETY_VIOLATION | 安全层 | 维修步骤缺失 LOTO，被门禁拦截重构 | 强制重构 + 告警 |
| BC-…LOW-01 | LOW_CONFIDENCE | 决策层 | 输入“设备好像有点问题”仅 0.70 | 转人工审核 |
| BC-…NO_ACTION-01 | NO_ACTION | 推理层 | 人身触电应急问题未命中标准章节 | 检索优化队列 |
| BC-…NO_ACTION-02 | NO_ACTION | 推理层 | 应急保障问题未命中标准章节 | 检索优化队列 |
| BC-…NO_ACTION-03 | NO_ACTION | 推理层 | 演练脚本问题未命中标准章节 | 检索优化队列 |
| BC-…NO_ACTION-04 | NO_ACTION | 推理层 | 抢修步骤问题未命中标准章节 | 检索优化队列 |
| BC-…NO_ACTION-05 | NO_ACTION | 推理层 | 电机烧毁应急问题未命中标准章节 | 检索优化队列 |

> 截图 `03-测试/截图/23-Badcase-治理台.png`、`24-Badcase-定位弹窗.png` 展示队列、阶段分布与证据。
> 说明：Badcase 已按“分类 + 标题”去重，重复评测与重复演示不会累加数量。

## 5. 闭环示例（ERR04 检索漂移）

1. **发现**：黄金集短码类问题中，ERR04 偶发命中 ERR02。
2. **定位**：Trace 显示 BM25 未命中短码，Dense 语义漂移。
3. **修复**：故障码精确命中加权 + 文档意图路由 + Parent 回填去重。
4. **复测**：短码类 Hit@3 100%，ERR04 Top-1 稳定为案例 51。
5. **关闭**：评测门禁 PASS，记录 commit 与配置版本。

## 6. 治理指标

| 指标 | 值 |
|---|---|
| Badcase 总数 | 7 |
| P0 未关闭 | 1 |
| 闭环率 | 0%（演示数据，等待治理操作） |
| 阶段覆盖 | 安全层 1、决策层 1、推理层 5 |
| 分类覆盖 | SAFETY_VIOLATION 1、LOW_CONFIDENCE 1、NO_ACTION 5 |

> 说明：演示数据刻意保留 OPEN 状态，便于现场演示“定位 → 修复 → 复测 → 关闭”的操作；真实上线后应持续下降。

## 7. 与质量门禁的联动

- 评测失败样本自动生成 Badcase，关联 Trace。
- 知识库/Prompt/模型变更后自动回归；指标下降超过 2pp 阻断发布。
- 安全类 Badcase 任一未关闭，门禁直接判定安全一票否决。
