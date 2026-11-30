# 工单7（03-4）：智能工单生成、ERP/EAM 集成与业务闭环

承接诊断六要素 → 生成标准工单 → 并发 ERP 校验备件（缺件预警 + 调拨草稿；ERP 未知阻断派工）→ 资质硬过滤 + 加权评分派工推荐 → 主管审批 → 显式状态机流转 → MCP 工具路由 → 维修回填/专家审核/知识飞轮。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `erp_tool.py`、`eam_tool.py`、`workorder_service.py`、`mcp_registry.py`、`knowledge_flywheel.py`、`api_workorder.py` |
| `测试/` | pyunit（15 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | 安装/启动/停止脚本 |

## 快速开始
```bash
python 研发/src/workorder_service.py     # 工单闭环演示（模块内）
python 测试/run_tests_and_report.py       # 15 用例 + 7 张截图
python 测试/性能压测/perf_test.py         # QPS/时延
uvicorn 研发.src.api_workorder:app --port 8007
```

## 验收（实测）
| 项 | 结果 |
|---|---|
| 单测 | 15/15 |
| 工单 | 六要素承接、幂等（单据唯一键）|
| ERP | IGBT 本地0/跨仓12，缺件预警 + 调拨草稿 |
| ERP 异常 | 未知阻断自动派工 |
| 派工 | 无资质硬排除（王工排除），推荐张工/赵工 |
| 审批 | 未审批不派工，审批后已派工 |
| 状态机 | 待创建→待审批→已派工→维修中→待审核→已关闭 |
| MCP | 4 工具三要素，写操作 requiresApproval 拦截 |
| 飞轮 | 发布/去重/回归回滚/异常队列 |
| 性能 | QPS 410，p95 46.8ms@16 |

## 环境
`D:\an\envs\rag`（Python 3.10）。生产态 ERP/EAM 用真实接口（Mock 已标注）。
