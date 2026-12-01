# 私有化部署、推理加速与多端交付

从 Docker Compose 到灰度回滚：FP16/INT8/AWQ 三档量化实测，20 并发 P95 2.8s，Web/移动/大屏三端可用。

- 工单：工单04：【部署真实上线型】工业设备故障智能诊断Agent私有化部署、推理加速与多端交付（04）
- 项目：工业设备故障智能诊断与工单管理 Agent（IFD-Agent）
- 主体：某重工智能科技集团（下称集团）

## 快速开始

```powershell
cd 研发
pip install -r requirements.txt
python scripts/bench_quant.py + scripts/loadtest.py
python -m pytest -q
```

## 目录结构

```text
研发/
├─ app.py                  # FastAPI 服务入口
├─ src/                    # 业务代码
│  ├─ 容器编排：5 个服务、健康检查、资源限制、数据卷
│  ├─ 推理加速：vLLM + AWQ-INT4，PagedAttention，连续批处理
│  ├─ 压测：20/50 并发，统计 P50/P95/错误率
│  ├─ 量化对比：FP16/INT8/AWQ 三档吞吐、显存、精度
│  ├─ 监控：8 条告警规则：延迟、错误率、显存、队列
│  ├─ CI/CD：lint→test→build→scan→stage→prod 六阶段
│  ├─ 回滚：保留上一版本镜像与配置，5 分钟回滚
│  └─ 三端：Web 工作台、移动端轻量页、大屏看板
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
