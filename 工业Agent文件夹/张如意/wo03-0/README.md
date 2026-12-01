# 工单03-0 · 四子工单端到端综合验收

**能力一句话**：把 03-1 知识工程、03-2 混合检索、03-3 诊断 Agent、03-4 工单闭环串成港口门机 ERR04 案例的 15 动作链，输出 18 维验收矩阵与 9 条一票否决逐条证据，全程 Trace、全链标注数据分级。

**降级清单（先看这里）**

- ⚠️ **ERR04 / 汇川 / IGBT / SCADA 测点 88℃、96A / ERP 库存全部 MOCK**：教学知识库对应词计数为 0，严禁声称来自教学原文或真实现场。
- ⚠️ **真实 SCADA/ERP/EAM 未接入**：本机无 Java/Scada-LTS、无 ERP/EAM，接口用 `common.tools` Mock 仿真（A16 降级）。
- ⚠️ **LLM 未真调用**：诊断走确定性规则加权，置信度非模型概率（A17 降级）。
- ⚠️ **MinerU/Qwen-VL/OCR 未真跑**：教学库均为 Markdown（A18 降级）。
- ⚠️ **Neo4j/Milvus/Qdrant 未连接**：图谱仅 Cypher/JSON 快照，向量为 hash 降级（只读消费子工单声明）。
- ⚠️ **本工单不回写其他工单目录**：子工单产物一律只读；产物只写 `wo03-0/data/artifacts/`。

## 实测摘要

| 项 | 结果 |
|---|---|
| 15 动作链 | 15/15 完成，顺序与工单原文 §5.1 一致 |
| 数据分级 | REAL_KB 2 步 / MOCK 13 步 |
| 综合验收矩阵 | 15/18 通过，通过率 **83.33%**（3 项环境降级） |
| 9 条一票否决 | **9/9 通过**，0 不通过，每条附证据与实现位置 |
| Trace | 15 spans（`common.trace.Tracer`） |
| 测试 | `10 passed`，0 skip / 0 xfail |

## 目录结构

```
wo03-0/
├── api.py                 # META + router + chat_turn
├── src/
│   ├── paths.py           # 只读产物装载器 / 唯一合法落盘出口
│   ├── pipeline.py        # 15 动作编排 + Tracer
│   └── acceptance.py      # 18 维矩阵 + 9 条一票否决核验
├── tests/test_wo03-0_e2e.py
├── docs/01-设计与实现.md（8章）, docs/02-测试结果.md
└── data/artifacts/wo03-0_pipeline.json, wo03-0_acceptance.json
```

## 运行

```bash
cd "D:/实训一/工单/人工智能NLP-工业设备故障智能诊断与工单管理Agent/人工智能NLP-工业设备故障智能诊断与工单管理Agent/delivery"
"C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe" -m pytest wo03-0/tests -q --basetemp=pytest_tmp/wo03-0
```

平台挂载后可用：`GET /api/wo03-0/pipeline`、`GET /api/wo03-0/acceptance`、
`GET /api/wo03-0/veto`、`GET /api/wo03-0/analysis`、`GET /api/wo03-0/meta`。
