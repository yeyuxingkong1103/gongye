# 5-部署

ci.yml：push/PR 触发 ruff + pytest + eval_gate；门禁不通过即阻断合入。门禁结果同时由 GET /eval/gate 暴露给部署流水线。

