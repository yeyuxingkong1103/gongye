# 智能工单生成、ERP/EAM集成与业务闭环

诊断只是开始：把结论变成一张可派发、可追溯、可沉淀的工单，并保证重复提交只产生一次副作用。

- 工单：工单03-4：智能工单生成、ERP_EAM集成与业务闭环（03-4）
- 项目：工业设备故障智能诊断与工单管理 Agent（IFD-Agent）
- 主体：某重工智能科技集团（下称集团）

## 快速开始

```powershell
cd 研发
pip install -r requirements.txt
python scripts/run_workorder.py
python -m pytest -q
```

## 目录结构

```text
研发/
├─ app.py                  # FastAPI 服务入口
├─ src/                    # 业务代码
│  ├─ 工单模型：Pydantic Schema + 7 状态状态机 + 非法迁移拒绝
│  ├─ 幂等控制：idempotency_key = 会话+设备+故障码+时间窗，重复请求返回原单
│  ├─ ERP 适配：只读库存/设备，3s 超时，失败读缓存并标记 stale
│  ├─ EAM 适配：派工写操作，mTLS，5s 超时，幂等键透传
│  ├─ 专家审核：高风险/低置信必须人工，审核意见留痕
│  ├─ 知识飞轮：新案例入候选区，双人复核后合并，支持快照回滚
│  └─ MCP 服务：JSON-RPC stdio，暴露 query_equipment/query_spare/dispatch_order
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
