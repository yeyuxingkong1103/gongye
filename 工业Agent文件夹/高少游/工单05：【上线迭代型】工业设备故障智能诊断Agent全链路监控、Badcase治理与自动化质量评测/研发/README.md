# 全链路监控、Badcase治理与自动化质量评测

上线不是终点：用 Trace 找准问题、用分级坏例推动修复、用质量门禁守住下一次发布。

- 工单：工单05：【上线迭代型】工业设备故障智能诊断Agent全链路监控、Badcase治理与自动化质量评测（05）
- 项目：工业设备故障智能诊断与工单管理 Agent（IFD-Agent）
- 主体：某重工智能科技集团（下称集团）

## 快速开始

```powershell
cd 研发
pip install -r requirements.txt
python scripts/eval_gate.py
python -m pytest -q
```

## 目录结构

```text
研发/
├─ app.py                  # FastAPI 服务入口
├─ src/                    # 业务代码
│  ├─ Trace 存储：span 树落库，支持按 trace_id 回放与慢请求 TopN
│  ├─ 坏例治理：P0-P3 分级、6 类归因、责任人与修复版本
│  ├─ RAG 评测：context recall/precision、faithfulness、answer relevancy
│  ├─ Agent 评测：任务成功/工具选择/参数正确/证据充分/安全合规/时延
│  ├─ 质量门禁：阈值判定 + 一票否决 + 发布拦截
│  └─ 运营看板：质量趋势、坏例分布、门禁历史
├─ scripts/                # 运行、图表、截图与视频脚本
├─ tests/                  # 单元与集成测试
├─ data/knowledge_base/    # 17 份工业知识文档
├─ data/golden/            # 122 条评测集
└─ output/                 # 运行结果 JSON 与截图
```

## 运行结果

| 指标 | 实测 | 口径 | 来源 |
|---|---|---|---|



## 文档索引

`技术文档.md`、`用户手册.md`、`01_核心实现原理.md`、`02_源码与函数索引.md`、`03_关键算法详解.md`、`04_Prompt设计与迭代.md`。
