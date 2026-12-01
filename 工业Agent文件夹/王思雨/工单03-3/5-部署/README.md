# 5-部署

Agent 服务配置：在 .env 配置 DEEPSEEK_API_KEY 与模型名（deepseek-flash）；无 Key 时自动降级 Mock LLM 并告警。startup 需设置 PYTHONPATH=src。

