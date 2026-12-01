# 工业混合检索与知识图谱增强引擎研发

黑话改写 + Dense/BM25 双路 + RRF 融合 + 重排 + GraphRAG：把 77.9% 拉到 95.1%，Token 成本还降了 24.2%。

- 工单：工单03-2：工业混合检索与知识图谱增强引擎研发（03-2）
- 项目：工业设备故障智能诊断与工单管理 Agent（IFD-Agent）
- 主体：某重工智能科技集团（下称集团）

## 快速开始

```powershell
cd 研发
pip install -r requirements.txt
python scripts/eval_retrieval.py
python -m pytest -q
```

## 目录结构

```text
研发/
├─ app.py                  # FastAPI 服务入口
├─ src/                    # 业务代码
│  ├─ 查询归一：70 条黑话映射、故障码补全、同义词扩展
│  ├─ 双路召回：Dense 取 60、BM25 取 60，路由限定候选集
│  ├─ RRF 融合：k=60，Dense 权重 1.0、BM25 权重 0.8，父块聚合
│  ├─ 重排器：RRF 归一 0.30 + 字粒度覆盖 0.45 + LCS 0.25，超时降级
│  ├─ GraphRAG：从命中实体出发 2 跳扩展部件/备件/安全条款
│  └─ 查询缓存：TTL 10min + 知识库版本号失效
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
