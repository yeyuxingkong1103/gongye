# Git 提交规范与 scope 映射表

> 生效时间：2026-11-30（S 级优化 S4）
> 背景：一致性核查 A2/工单03-1 P13 指出，实际提交 scope 使用了工单号
> （如 `feat(03-1)`），而工单要求的示例为模块名（如 `feat(parser)`）。
> 历史提交**不重写**（用户既定规范），自本表定稿起，所有新提交按本规范执行。

## 一、提交信息格式

```
<type>(<scope>): <subject> #<工单号>
```

- `type`：feat / fix / perf / docs / test / style / refactor / chore / ci
- `scope`：**模块名**（见第二节映射表），不再使用工单号
- `subject`：一句话说明变更内容与关键数字（如指标、行数）
- 尾部 `#<工单号>`：保留工单关联（01~06 或 03-0~03-4），与 scope 互补

## 二、scope 映射表（模块名定稿）

| 工单/阶段 | scope | 覆盖范围 |
|---|---|---|
| 01 产业认知 | `survey` | ROI 核算、数据源盘点、术语词典、资产台账 |
| 02 MVP RAG | `mvp` | 切块/嵌入/向量库/流水线、黄金集、白盒工作台 |
| 03-1 知识工程 | `ke` | 解析器、锚点切块、五元组图谱、知识库文档 |
| 03-2 混合检索 | `retrieval` | Dense/BM25 双路、RRF/Reranker、黑话改写、注入过滤 |
| 03-3 诊断 Agent | `agent` | State/Checkpoint、SCADA 工具链、证据融合、Handoff |
| 03-4 工单闭环 | `workorder` | 工单 Schema、幂等生成、ERP/EAM 状态机、契约 |
| 04 私有化部署 | `deploy` | 推理服务、Compose、网关、压测、灰度回滚、镜像 |
| 05 监控与治理 | `quality` | Trace、Badcase 台账、评测、门禁、数据飞轮 |
| 06 在线应用 | `webapp` | HTTP 服务、SQLite、SPA、CDP E2E |
| 流程/合规 | `process` | Git 合规、验收对照、核查报告、CHANGELOG |

## 三、历史偏差的如实说明

- v1.2.2 之前共 19 种 `type(工单号)` 形式 scope（如 `feat(03-1)×5`、
  `perf(03-1)×1`、`fix(03-1)×1`、`docs(03-2)×1` 等），全部保留不改写；
  工单关联反而因此更显式，属于"格式偏差"而非"信息缺失"。
- `p0` scope（3 条）为 P0 合规专项期间使用，语义接近本表 `process`，
  一并保留为历史记录。

## 四、落地验证方式

- 本表入库后的**第一个提交即按本规范执行**（scope=`process`），
  后续每次提交可复核 `git log --pretty=format:"%s"` 验证；
- 工单关联查询不受影响：`git log --all --grep="#03-1" --fixed-strings`。
