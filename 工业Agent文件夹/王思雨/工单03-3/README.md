# 工单03-3：工业设备故障智能诊断 Agent 研发

| 子目录 | 交付内容 | 对应工单要求 |
|---|---|---|
| 1-设计 | 多智能体选型报告.md | 单/多智能体选型论证 |
| 2-研发 | prompts.py、diagnose.py、safety.py、state.py、memory.py、multi.py | 结构化 Prompt、JSON Schema 校验、LOTO 强制、置信度门 |
| 3-测试 | test_injection.py、test_smoke.py、traces.jsonl | 注入防护、诊断链路 Trace |
| 4-优化 | README.md | Prompt 自愈重试与置信度调优 |
| 5-部署 | README.md | Agent 服务与 LLM 配置说明 |

## 补充交付（按用户要求）
- 2-研发/frontend/：本工单独立前端页面（PC/PAD/手机自适应）
- 5-部署/：一键启动环境.bat、一键启动前后端.bat、一键关闭前后端.bat
- 3-测试/截图/：本工单测试截图（PC 端 + 手机端，已命名）

