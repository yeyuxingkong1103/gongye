"""Agent 工具集：SCADA 取数 / ERP 查备件 / EAM 派工（工单03-3、03-4）。

每个工具均提供：
- mock：确定性离线实现（MOCK_LLM / 无外部地址时），保证全链路 trace 可复现；
- real：HTTP 调用真实系统，超时/失败自动降级到 mock，不阻断诊断主流程。
"""
