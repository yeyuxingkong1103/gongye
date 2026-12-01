# Badcase Git Issue 记录（本地仓库）

> 说明：本机无远程 Git 托管，按 Git Issue 模板在本地仓库留痕。
> 生命周期：发现（OPEN）→ 分析 → 修复 → 复测 → 关闭（CLOSED）。

## Issue 模板

```text
标题：[Badcase][P?][类型] 一句话描述
标签：badcase / 七类之一 / P0-P3 / 模块（检索/生成/工具/安全）
正文：Trace ID、用户问题、预期、实际、错误阶段、证据、治理方案
验收：原问题复测通过 + 回归指标不下降 + 关联 Issue 关闭
```

## BC-20261127-001｜TOOL_FAILURE｜P2｜CLOSED

- **Trace ID**: `t1`
- **用户问题**: q
- **预期结果**: e
- **实际结果**: a
- **错误阶段**: scada_query
- **错误类型**: TOOL_FAILURE
- **严重等级**: P2
- **治理方案**: 检查工具超时/熔断与降级路径；补充主备切换与失败告警。
- **复测结果**: {"passed": true, "trace_id": "t2"}

---
