# 工单03-4 PR 记录

## 1. 分支拓扑

```text
* 647ffc3 (HEAD -> main, tag: v1.0.0) docs: 设计、API、测试、MCP 对比、部署与验收文档
* 02aaf70 feat(deploy): 安装启停脚本、JMeter 压测与评测脚本
* 498582b test(integration): 业务闭环与 HTTP 接口集成测试
* 15ecaf4 feat(api): FastAPI 接口、统一响应与错误映射
* 9456db2 feat(orchestrator): Runtime 装配与端到端业务闭环
*   d8a9d3a Merge PR #4: MCP Server 与工具契约
|\
| * 8f1d80f (feature/mcp) test(mcp): 契约校验、审批令牌、注入清洗与对比评测
| * bfdf615 feat(mcp): MCP Server、契约注册与动态工具路由
|/
*   13c628f Merge PR #3: 维修反馈与知识沉淀
|\
| * d6432fe (feature/knowledge) test(knowledge): 反馈审核、去重、回归失败回滚单测
| * 5f8f98f feat(knowledge): 案例蒸馏、向量/图谱增量与版本回滚
| * 3da499e feat(feedback): 维修反馈校验与专家审核流转
|/
*   431edf4 Merge PR #2: EAM 智能派工与主管审批
|\
| * 63b6b13 (feature/eam) test(eam): 派工推荐、审批令牌与越权拦截单测
| * f2c2a1a feat(eam): 资质硬过滤、加权评分与 HITL 审批派工
|/
*   6ea4c57 Merge PR #1: ERP 备件查询与调拨草稿
|\
| * aef450b (feature/erp) test(erp): 并发 p95、超时阻断与调拨草稿单测
| * 467fb59 feat(erp): 备件库存异步查询、超时重试与库存未知 Fallback
|/
* d456371 test(workorder): 工单生成、幂等与状态机单测
* 0c5db6f feat(workorder): 状态机、工单服务与变更留痕
* 6573059 feat(workorder): 标准工单 Schema、诊断映射与建单守卫
* 3b13e8c feat(common): 配置、错误码、RBAC、事件与分层存储
* 47fcd4e chore: 初始化工程脚手架与配置资产
```

共 **20+ 次提交**（含 4 次 `--no-ff` 合并），4 个功能 PR 覆盖 MCP / ERP / EAM / 知识沉淀。

## 2. PR #1：ERP 备件库存查询

| 项 | 内容 |
|---|---|
| 源分支 → 目标分支 | `feature/erp` → `main` |
| 合并提交 | `6ea4c57` |
| 功能提交 | `467fb59` feat(erp)、`aef450b` test(erp) |

**改动点**

- `研发/src/wo034/erp/client.py`：`query_part/query_many` 异步并发、超时、指数退避重试、TTL 缓存；
- `研发/src/wo034/erp/mock_backend.py`：5 维度库存 Mock，支持 `none/timeout/down/flaky` 故障注入；
- `研发/src/wo034/erp/spare_tool.py`：`query_spare_inventory(part_no, site_id)`、缺件调拨草稿、派工准入判断；
- `研发/src/wo034/erp/metrics.py`：p50/p95/p99、Fallback 计数、最大并发；
- `设计/contracts/tools/erp_query_spare_inventory.json`、`erp_commit_transfer.json`；
- `测试/tests/test_erp.py` 10 条。

**验收红线**

- 超时/异常 → `stock_data_status=UNKNOWN`、`allow_dispatch=false`，**阻断自动派工**；
- 缺件仅生成 `DRAFT` 调拨草稿，不提交、不扣库存；
- 未授权主体不能提交调拨或扣库存（RBAC）。

**验证**：`pytest 测试/tests/test_erp.py` 10 passed；`run_eval` ERP p95 ≈ 40 ms，5 维度并发。

## 3. PR #2：EAM 智能派工

| 项 | 内容 |
|---|---|
| 源分支 → 目标分支 | `feature/eam` → `main` |
| 合并提交 | `431edf4` |
| 功能提交 | `f2c2a1a` feat(eam)、`63b6b13` test(eam) |

**改动点**

- `eam/matching.py`：资质/排班/基地**硬过滤**后按 `0.4S+0.3E+0.2W+0.1L` 评分，输出推荐理由与排除原因；
- `eam/approval.py`：主管 HITL 审批、审批令牌签发/校验（TTL 1800s）；
- `eam/client.py` + `eam/mock_backend.py`：`POST /api/eam/v1/workorder/create_and_dispatch` 同语义 Mock；
- `eam/service.py`：推荐 → 审批 → 派工 → 状态同步，写 MySQL + MongoDB 并触发事件；
- `设计/contracts/tools/eam_create_and_dispatch.json`、`eam_update_workorder_status.json`；
- `测试/tests/test_dispatch.py` 12 条。

**验收红线**

- 无高压证/非当班/跨基地人员被硬过滤；
- 未经审批不得派工；越权指定未入围人员返回 403/拒绝并告警；
- 状态机 `待创建→待审批→已派工→维修中→待审核→已关闭`，每次流转双写并触发事件。

**验证**：12 passed；推荐名单 T-1003 居首，T-1001/T-1005 出现在排除原因。

## 4. PR #3：维修反馈与知识沉淀

| 项 | 内容 |
|---|---|
| 源分支 → 目标分支 | `feature/knowledge` → `main` |
| 合并提交 | `13c628f` |
| 功能提交 | `3da499e` feedback、`5f8f98f` knowledge、`d6432fe` tests |

**改动点**

- `feedback/models.py`：实际根因、步骤、照片/报告后缀、备件、工时、试运行校验；诊断偏差 `mismatch`；
- `feedback/service.py`：通过 / 退回 / 补充 / 驳回，未审核不得入知识库；
- `knowledge/distiller.py`：已关闭且审核通过 → 标准案例，字段完整性与证据校验；
- `knowledge/pipeline.py`：去重 → 快照 → 向量/图谱/Golden 增量 → 回归（hit@3 ≥ 0.8）→ 失败自动回滚 + 异常队列；
- `knowledge/vector_store.py`、`graph_store.py`、`golden.py`；版本号关联 Commit；
- `设计/contracts/tools/knowledge_publish_case.json`；
- `测试/tests/test_feedback.py` 11 条、`测试/tests/test_knowledge.py` 10 条。

**验收红线**

- 未审核工单发布知识 → 拒绝并入异常队列；
- 相似/同工单案例去重，避免重复入库；
- 回归失败自动回滚到上一版本，版本登记可追溯 Commit。

**验证**：21 passed；闭环发布 `v0.1.1`，回归 hit@3 = 1.0。

## 5. PR #4：MCP Server 与工具契约

| 项 | 内容 |
|---|---|
| 源分支 → 目标分支 | `feature/mcp` → `main` |
| 合并提交 | `d8a9d3a` |
| 功能提交 | `bfdf615` feat(mcp)、`8f1d80f` test(mcp) |

**改动点**

- `设计/contracts/tools/scada_query_points.json`（补齐第 6 个工具契约）；
- `mcp/registry.py`：契约加载、`list_tools`、bigram + keywords 动态发现、Schema 校验、超时重试、错误码、调用审计；
- `mcp/guard.py`：工具描述/返回值注入清洗；
- `mcp/server.py`：JSON-RPC `initialize/tools/list/tools/call/ping`；
- `mcp/router.py`：硬编码 vs MCP 双策略与评测；
- `mcp/comparison.py`：生成对比报告；
- `部署/scripts/mcp_server_stdio.py`：stdio 版 MCP Server；
- `测试/tests/test_mcp.py` 11 条。

**验收红线**

- 写工具 `requiresApproval=true`，缺令牌返回 `APPROVAL_REQUIRED`；
- 契约必须含 `name/description/inputSchema`，描述经防注入清洗；
- 只读工具允许自主调用，写工具必须审批令牌。

**验证**：11 passed；21 条 Golden 用例 MCP 100%/100%，硬编码 85.71%/57.14%。

## 6. 主干集成提交

| 提交 | 说明 |
|---|---|
| `9456db2` | Runtime 装配全部服务，ClosedLoop 端到端编排 |
| `15ecaf4` | FastAPI 全部端点、统一响应与 `WoError` 错误映射 |
| `498582b` | 闭环与 API 集成测试 13 条（合计 79 条） |
| `02aaf70` | 部署脚本、JMeter、评测/压测/图表脚本 |
| `647ffc3` | 全套交付文档、图表截图与 `data/eval` 评测数据 |

## 7. 发布

```bash
git tag -a v1.0.0 -m "工单03-4 首发：工单/ERP/EAM/反馈/知识/MCP 全链路"
git log --graph --oneline --all --decorate
```

发布基线验证：`python3 -m pytest` → **79 passed**；`python3 优化/scripts/run_eval.py` → 闭环 `已关闭`、`v0.1.1`、回归 1.0。
