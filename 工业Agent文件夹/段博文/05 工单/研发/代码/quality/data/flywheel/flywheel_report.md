# 数据飞轮闭环报告

- 时间：2026-11-27T20:14:26
- 结论：**PASS**

## 闭环步骤

1. 线上反馈：读取 raw_feedback.jsonl
2. Badcase 识别与人工复核：项目组内部专家角色签核
3. 脱敏：手机号/邮箱/姓名已掩码
4. 知识更新：新增案例-ERR15编码器通讯超时.md（380 字）
5. Golden 补充：新增 GT-110, GT-111
6. 自动回归：同一 30 条样本对比新增知识前后
7. 门禁发布：回退不超过 2 个百分点则放行

## 回归指标

| 指标 | 更新前 | 更新后 | 变化 |
|---|---|---|---|
| context_recall | 0.9015 | 0.8995 | -0.0020 |
| faithfulness | 0.9428 | 0.9428 | +0.0000 |
| answer_relevance | 0.7581 | 0.7575 | -0.0006 |

新增样本指标：{"count": 2, "context_recall": 1.0, "faithfulness": 1.0, "answer_relevance": 0.7752, "passed_items": 2, "failed_items": 0, "flags": {}, "categories": {"fault_code_ERR15": {"count": 2, "context_recall": 1.0, "faithfulness": 1.0, "answer_relevance": 0.7752}}}

新增知识经复核、脱敏后入库；同一样本回归三指标下降均未超过 2 个百分点，允许进入门禁发布。
