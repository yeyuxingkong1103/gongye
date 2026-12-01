# 工单05：上线迭代（全链路监控 / Badcase 治理 / 自动化质量评测）

| 子目录 | 交付内容 | 对应工单要求 |
|---|---|---|
| 1-设计 | README.md | 监控—发现—评测—门禁闭环设计 |
| 2-研发 | monitor/（trace、badcase）、eval/（eval_gate、golden、rag_eval） | Trace 追踪、Badcase 分类、自动评测 |
| 3-测试 | eval_gate_result.json、badcases_hybrid.jsonl、README.md | 门禁结果与 badcase 治理 |
| 4-优化 | README.md | Badcase 修复台账 |
| 5-部署 | ci.yml、README.md | 质量门禁接入 CI |

## 补充交付（按用户要求）
- 2-研发/frontend/：本工单独立前端页面（PC/PAD/手机自适应）
- 5-部署/：一键启动环境.bat、一键启动前后端.bat、一键关闭前后端.bat
- 3-测试/截图/：本工单测试截图（PC 端 + 手机端，已命名）

