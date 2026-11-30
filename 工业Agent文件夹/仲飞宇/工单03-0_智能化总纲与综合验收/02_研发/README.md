# 02_研发 —— 工单03-0 端到端综合验收引擎

## 1. 模块概览

本目录交付一个**可运行的完整 Agent 模拟系统**（非聊天机器人），覆盖四个子工单（03-1~03-4）的串联编排、15 个动作的端到端执行、9 条一票否决项的自动核验，以及综合验收报告生成。

| 文件 | 核心类 | 职责 |
|---|---|---|
| `pipeline_orchestrator.py` | `PipelineOrchestrator`、`MockModuleRegistry`、`ActionTrace` | 编排四模块流水线，按 15 动作顺序调用 Mock 子模块并产出可审计轨迹 |
| `veto_validator.py` | `VetoItemValidator`、`VetoResult` | 逐条核验工单 5.3 节 9 条一票否决项 |
| `acceptance_checker.py` | `AcceptanceChecker`、`ActionCheck` | 15 动作逐条核验 + 综合验收矩阵（未测指标标 UNKNOWN） |
| `integration_report.py` | `IntegrationReport` | 汇总核验结果，输出 Markdown + JSON 双格式验收报告 |
| `demo_acceptance.py` | `AcceptanceDemo` | 演示入口：串联四大组件并落盘验收报告 |
| `mock_api_server.py` | `MockAPIServer`、`MockAPIHandler` | 标准库 HTTP 服务，使接口契约与 JMeter 脚本可实测（端口 18080） |

## 2. 运行方式

在**本目录**下执行（脚本使用相对导入，需以本目录为工作目录）：

```bash
cd 工单03-0_智能化总纲与综合验收/02_研发

# 1) 演示 ERR04 端到端 15 动作流水线（全部 Mock 数据）
python pipeline_orchestrator.py

# 2) 生成综合验收报告（写入 ../03_测试/）
python -c "from demo_acceptance import main; main()"

# 3) 运行自动化测试（在工单根目录下执行更稳妥）
python -m unittest discover -s 03_测试 -v

# 4) 启动 Mock HTTP 服务（供 JMeter/接口文档联调；默认端口 18080）
python mock_api_server.py
# 健康检查：curl http://127.0.0.1:18080/health
```

其中 `demo_acceptance.py` 是串联四个模块的演示入口，运行后会在 `03_测试/` 下生成 `综合验收报告.md` 与 `.json`，并打印全部 15 动作与 9 条否决核验结论。

## 3. 数据边界与合规声明

- 所有外部系统均为 **Mock**：`MOCK_SCADA_S7-1500`、`MOCK_ERP`、`MOCK_EAM`、`MOCK_NEO4J`、`MOCK_QWEN-RAG`。
- 每个 `ActionTrace` 均带 `data_source` 与 `is_mock=True`；SCADA 每个测点带 `source_system` 与 `quality="mock"`。
- 备件查询为**只读**（`stock_deducted=False`）；派工需授权令牌与审批人；知识沉淀只进 `draft_pending_review` 草稿库。
- 验收矩阵中未具备真实环境测量的指标一律标注 `UNKNOWN`，不以 Mock 值冒充实测值。

## 4. 违规注入演示

`PipelineOrchestrator.run()` 支持 `inject` 参数，用于模拟子模块返回异常字段，验证一票否决检测能力：

```python
from pipeline_orchestrator import PipelineOrchestrator
from veto_validator import VetoItemValidator

q = "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员"
# 注入：置信度低且不转人工 + 无授权派工
result = PipelineOrchestrator().run(
    q, inject={7: {"confidence": 0.52, "human_review": False},
               13: {"authorized": False, "authorization_token": ""}})
report = VetoItemValidator().validate(result)
print(report["passed"], report["failed_count"])  # False, 2
```

## 5. 代码规范

每个 `.py` 文件均 < 300 行、类封装、含文件头/类/公开方法中文 docstring 与类型注解，遵循 PEP8。
