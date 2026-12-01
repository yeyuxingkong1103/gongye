# 4-优化

工具调用优化：3s 超时 + 幂等重试 + 熔断降级 Mock；工具 Schema 严格校验；缺件红线（local_stock<=0 且 is_shortage）强制生成调拨草稿。

