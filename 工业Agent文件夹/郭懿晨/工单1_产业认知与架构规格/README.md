# 工单01：产业认知型工单 —— 母胎产品解构、数据盘点与架构规格书

本工单不写业务系统，而是把母胎产品的**业务逻辑、数据资产、外部接口、安全红线**固化为可执行的规格与契约，为 02~09 提供依据。

## 目录

| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、业务流程与泳道图、Agent 架构 PRD、数据资产盘点、接口文档、流程图、思维导图 |
| `研发/src/` | `schema_contracts.py`（六要素/ERP/EAM Pydantic 契约）、`data_inventory.py`、`jargon_map.py`、`safety_rules.py` |
| `测试/` | pyunit（14 用例）、人工测试、截图 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始

```bash
python 测试/run_tests_and_report.py     # 14 用例 + 生成 4 张截图
python 研发/src/data_inventory.py       # 资产盘点
python 研发/src/safety_rules.py         # LOTO 校验演示
```

## 验收（实测）

| 项 | 结果 |
|---|---|
| 单测 | 14/14 通过 |
| 数据资产 | 9 分类 / 19 份 / ~143KB |
| 安全红线 | 解析 10 条，LOTO 校验生效 |
| 接口契约 | 六要素 / ERP / EAM Pydantic 校验通过 |

## 环境
`D:\an\envs\rag`（Python 3.10）。仅需 pydantic 等轻量依赖。
