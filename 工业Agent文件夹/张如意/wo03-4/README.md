# 工单03-4 · 智能工单生成、ERP/EAM 集成与业务闭环

**能力一句话**：承接 03-3 六要素诊断 JSON 幂等生成标准工单（`WO-YYYYMMDD-NNN`），ERP 4 路并发查备件并缺件预警/跨仓调拨草稿，EAM 资质硬过滤 + 主管审批派工 + 六态状态机，维修回填经专家审核后由知识飞轮快照/版本/回滚沉淀，7 个 MCP 工具动态发现并给出 Tool Selection Accuracy 对比。

## 降级清单（一句话版）
无 MySQL/Redis/MongoDB → SQLite + 字典TTL + JSONL；无真实 ERP/EAM/SCADA 与 Java 部署 → `common.tools` 全 MOCK 标注；无 Milvus/Qdrant/Neo4j → dict 快照 + `mock-` Commit；MCP 已补真实 stdio Server 进程（`mcp_server.py` + `mcp_client_demo.py`）；工具契约已入 `contracts/tools/`；Git 提交/PR 由总交付统一建立；批量评测走确定性逻辑，未调在线 LLM。

## 目录
```
wo03-4/
├── api.py                       # META + router(/api/wo03-4/*) + chat_turn
├── src/
│   ├── schema.py                # 六要素承接 + 三类拦截 + 工单号 + 工单Schema
│   ├── storage.py               # SQLite主数据 + 字典TTL队列/缓存 + JSONL状态日志
│   ├── security.py              # 角色/基地权限 + 越权告警
│   ├── erp.py                   # 4路并发+p95+超时重试Fallback+缺件调拨+写操作门禁
│   ├── eam.py                   # 六态状态机+事件+资质硬过滤SEWL+主管HITL
│   ├── review.py                # 维修回填+专家四结论+根因不一致标记
│   ├── flywheel.py              # 案例转换+重复检测+快照/版本/Commit/Rollback+异常队列
│   ├── mcp.py                   # 7工具三要素+动态发现+注入过滤+选择准确率对比
│   └── workflow.py              # SAMPLES+端到端编排+analysis+产物落盘
├── tests/test_wo03-4_workorder.py  # 12 项真实断言（0 skip/xfail）
├── docs/01-设计与实现.md          # 8 章
├── docs/02-测试结果.md            # 真实 pytest 输出 + 诚实清单
└── data/artifacts/wo03-4_*.json    # 工单/库存/派工/状态/MCP/飞轮/对比产物
```

## 跑测
```bash
cd "D:/实训一/工单/人工智能NLP-工业设备故障智能诊断与工单管理Agent/人工智能NLP-工业设备故障智能诊断与工单管理Agent/delivery"
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" -m pytest wo03-4/tests -q --basetemp=pytest_tmp/wo03-4
# ............                                                             [100%]
# 12 passed in 10.31s
```

## 实测要点
- 六要素合规率 **1.0**（3 样例 × 6 字段 = 18/18）；1 条低置信度 0.7124 被拦截不建单。
- 幂等：同键重试 `retry_created=False`、`same_workorder_id=True`，主数据不重复建单。
- ERP：并发 **8** 路，p95 **≈1.04ms**（MOCK 进程内延迟，1~5ms 波动）；熔断器 local_stock=0 → 缺件预警 + 调拨草稿（eta 1.5 天）。
- 超时治理：attempts=3 → `库存未知` → `blocks_dispatch=True`，派工返回 `ERP_BLOCKED`。
- 权限：viewer 建单/扣减/调拨/派工 **4/4 拒绝**并告警；高压作业候选 **1/1** 持"高压电工持证"。
- 状态机：六态全流转，事件日志逐条记录前值/后值/操作人/时间。
- 飞轮：回归失败快照恢复 + 异常队列；重复冲突 `DUPLICATE_CONFLICT`；按版本 Rollback 实测通过。
- MCP：**7 工具**（4 写需审批）；Tool Selection Accuracy **0.5714 → 1.0**（7 Golden Case）。

## 接口
- `POST /api/wo03-4/workorder` — 六要素 JSON 生成标准工单（幂等）
- `POST /api/wo03-4/inventory` — ERP 并发查备件 / 缺件调拨 / 可选扣减
- `POST /api/wo03-4/dispatch` — 推荐名单 / 主管审批派工
- `GET  /api/wo03-4/state` — 工单状态 + 事件日志 + 越权告警
- `GET  /api/wo03-4/flywheel` — 知识飞轮状态；`POST /api/wo03-4/flywheel/publish` — 发布/回滚
- `GET  /api/wo03-4/mcp` — MCP 工具 / 动态发现轨迹 / 选择准确率对比
- `GET  /api/wo03-4/analysis` — 批量评测汇总 + 产物落盘
- `GET  /api/wo03-4/safety` — LOTO 五步 / 六要素 / 权限拒绝原因
- `POST /api/wo03-4/chat` — 平台统一对话（`chat_turn`）

## 2026-12-01 补强

- **真实 MCP stdio Server**：`mcp_server.py`（JSON-RPC 2.0，新行分隔）支持 initialize / tools/list /
  tools/call；`mcp_client_demo.py` 子进程拉起并动态发现 7 个工具，只读工具可调、写工具无审批返回
  `APPROVAL_REQUIRED`，带审批成功；证据 `data/artifacts/wo03-4_mcp_stdio_demo.json`。
- **工具契约**：`contracts/tools/{scada_get_point,erp_query_inventory,eam_create_and_dispatch}.yaml`，
  与运行时 `src/mcp.py::TOOLS` 逐字段比对（名称/参数 Schema/审批标记）。
- **迁移脚本**：`migrations/001_init.sql`（workorders/state_logs/security_alerts，幂等键与索引）。
- **测试**：12 → 14 passed。
