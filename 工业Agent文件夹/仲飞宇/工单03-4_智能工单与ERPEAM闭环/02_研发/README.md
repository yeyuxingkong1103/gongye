# 工单 03-4 研发模块说明

> 智能工单生成、ERP/EAM 集成与业务闭环 · 教学演示代码
> 运行环境：Python 3.13.14，零外部业务依赖（仅需标准库；制图/截图需要 Pillow）

## 一、模块清单与类职责

| 文件 | 核心类 | 职责 |
|---|---|---|
| `config.py` | 无（配置常量） | 角色权限矩阵、评分权重、Mock 库存/人员/SCADA 数据、统一错误码 |
| `models.py` | `DiagnosisPayload`、`Workorder`、`FeedbackRecord`、`ExpertReview`、`ValidationResult` | 03-3 诊断载荷、14 字段标准工单、维修反馈、专家审核模型；三类拦截校验 |
| `mock_storage.py` | `InMemoryMySQL`、`InMemoryRedis`、`InMemoryMongoDB`、`PerformanceMonitor` | 三层存储的可运行 Mock（接口与真实驱动同名），p95 计算 |
| `workorder_generator.py` | `WorkorderGenerator` | 任务1：Schema 映射、三类拦截、幂等、三层存储留痕 |
| `erp_inventory_tool.py` | `ERPInventoryTool` | 任务2：`query_spare_inventory` 异步并发、超时重试+Fallback、调拨草稿、写操作授权 |
| `state_machine.py` | `WorkorderState`、`StateMachine`、`StateEvent` | 任务3/4：六状态显式流转、转移表、事件触发、双写留痕 |
| `eam_dispatch_service.py` | `EAMDispatchService` | 任务3：资质硬过滤、`0.35S+0.25E+0.20W+0.20L` 评分、主管审批门禁、越权告警 |
| `knowledge_flywheel.py` | `KnowledgeFlywheel` | 任务4/5：专家审核门禁、重复/字段校验、快照回滚、向量库+图谱增量、Golden Test Set |
| `mcp_tool_server.py` | `MCPToolServer` | 任务6：三要素注册、动态发现、权限分级、防注入、选择准确率对比 |
| `demo_run.py` | `DemoRunner` | 端到端演示编排：串起六项任务，产出真实 JSON 样本与 MCP 配置 |

## 二、运行方式

```bash
# 1. 端到端演示（生成 sample_workorder.json 与 mcp_config.json）
python 02_研发/demo_run.py

# 2. 单元测试（从工单03-4根目录执行）
python -m unittest discover -s 03_测试 -v

# 3. 截图渲染（读取真实运行结果生成 PNG）
python 03_测试/render_screenshots.py
```

> 所有脚本使用相对自身目录的路径，可从任意工作目录执行。

## 三、关键设计落实点

### 3.1 派工评分公式（代码级落实）
`EAMDispatchService.compute_score()`：
```python
s = len(skills & need) / len(need)          # S 技能资质匹配度
e = candidate["experience"]                  # E 故障维修经验
w = 1.0 - candidate["load"]                  # W 工作负荷适配度
l = 1.0 if site == site_id else 0.4          # L 基地地理适配度
Score = 0.35*S + 0.25*E + 0.20*W + 0.20*L
```
**资质硬过滤先于评分**：`filter_by_qualification()` 在 `recommend()` 中先执行，
无高压电工资质的"李某"虽经验 1.0 仍被剔除，演示输出可见 `filtered_out`。

### 3.2 幂等
`WorkorderGenerator.generate()`：
- MySQL 唯一键 `workorder_id` + `insert_if_absent()`；
- 按 `idempotency_key`（默认 `diagnosis_id`）前置查重；
- Redis `setnx(lock:wo:{key})` 并发锁；
- 重试返回同一工单号，`created=false`。

### 3.3 状态机
`StateMachine.transition()` 用 `TRANSITIONS` 转移表校验，非法流转返回 `ERR_ILLEGAL_STATE`；
每次合法流转写 MySQL + MongoDB + Redis，并产生带 `trace_id` 的 `StateEvent` 回调监听器。

### 3.4 MCP 三要素与权限
`MCPToolServer.register()` 强制 `name/description/inputSchema`；`tools_list()` 输出三要素；
`call_tool()` 顺序校验 Schema → `requiresApproval` → 角色权限 → 防注入 → handler；
`evaluate_tool_selection()` 在 6 条 Golden Test Case 上实测硬编码 vs MCP 准确率。

## 四、数据真实性声明

- ERP 库存、EAM 人员、SCADA 测点均为 **Mock**，响应中 `stock_data_status="MOCK"`。
- 无真实 Git 环境时 `commit_sha="UNKNOWN"`；照片字段标注 `"UNKNOWN"`。
- `sample_workorder.json` 由本代码真实运行生成，非企业真实工单。
- 性能数据由 `PerformanceMonitor` 本机实测，见 `03_测试/性能测试报告.md`。

## 五、与真实环境对接

Mock 层方法与真实 SDK 同名：

| Mock 类 | 真实替代 | 需替换的方法 |
|---|---|---|
| `InMemoryMySQL` | PyMySQL / SQLAlchemy | `insert_if_absent`, `update`, `get`, `find_by_idempotency` |
| `InMemoryRedis` | redis-py | `set`, `get`, `setnx`, `lpush` |
| `InMemoryMongoDB` | PyMongo | `insert`, `find`, `create_index` |
| `ERPInventoryTool._fetch_*` | aiohttp/httpx 请求 ERP | 保持签名，替换内部实现 |
| `EAMDispatchService.create_and_dispatch` | FastAPI 客户端 | 替换为 HTTP POST 调用 |

替换后业务层代码无需改动。
