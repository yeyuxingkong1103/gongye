# 工单02 · MVP 最小运行闭环（通用 RAG 基线）

> 工单类型：MVP + 验证型｜对标母胎：《基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统》
> 目标：跑通"离线建库 + 在线问答评测"最小闭环，量化纯向量检索基线（78%±2%），抓包三大工业场景缺陷。

---

## 一、四大交付物

| # | 交付物 | 路径 | 验收标准 |
|---|---|---|---|
| 1 | 《MVP 最小运行闭环原型系统》 | `研发/src/mvp_rag/` + `研发/src/app_mvp_debugger.py` | 完整导入 8 目录 Markdown；Streamlit 跑通问答 + 白盒召回透视；常识提问输出自然语言建议 |
| 2 | 《基于故障推演的黄金测试集》 | `测试/data/golden_qa_v1.jsonl` | ≥100 条（实测 105 条）；短码/元器件 ≥40%（实测 47.6%）；每条含期望文档、核心实体、LOTO 安全基准 |
| 3 | 《MVP 自动化压测执行流水线与工具脚本》 | `研发/src/tools/eval_pipeline.py` | 并发跑全量；自动计算 Hit@3、耗时、Token；产出 `eval_results_raw.json` |
| 4 | 《现场排雷与通用 RAG 缺陷解剖分析报告》 | `优化/WO-002-REPORT.pdf` + `优化/WO-002-badcases.xlsx` | 基线锁定；≥20 例 Badcase；三大缺陷量化占比；工单03改造映射 |

---

## 二、目录结构

```
工单02/
├── README.md
├── 设计/                 # 需求、业务架构、接口说明
├── 研发/                 # src全部源码、data只读知识资产
├── 测试/                 # tests、黄金集、夹具、验收截图与记录
├── 优化/                 # JMeter计划、badcase、测量报告
└── 部署/                 # Linux安装、启停、依赖与容器配置
```


---

## 三、快速开始

```bash
# 1) 安装环境（venv + 依赖 + 下载 bge 模型）
bash 部署/install_env.sh

# 2) 配置模型路径
export MVP_EMBED_MODEL="$HOME/models/bge-large-zh-v1.5"

# 3) 建库
python 研发/src/tools/build_index.py --force

# 4) 生成黄金测试集（已随包提供，如需重建）
python 研发/src/tools/generate_golden_set.py

# 5) 批量评测
python 研发/src/tools/eval_pipeline.py --concurrency 8

# 6) 启动白盒工作台
bash 部署/start_app.sh      # http://localhost:8501

# 7) 启动 HTTP 接口
bash 部署/start_api.sh      # http://localhost:8010/docs
```

环境变量：

| 变量 | 说明 | 默认 |
|---|---|---|
| `MVP_EMBED_MODEL` | bge 模型名或本地路径 | BAAI/bge-large-zh-v1.5 |
| `MVP_EMBED_BACKEND` | bge / hash（hash 仅离线兜底） | bge |
| `MVP_LLM_BASE_URL` | 基座模型 OpenAI 兼容地址 | 空（走抽取式兜底） |
| `MVP_LLM_API_KEY` | API Key | 空 |
| `MVP_LLM_MODEL` | 模型名 | deepseek-chat |

---

## 四、测试

```bash
# 单元测试
python -m pytest -q 测试/tests

# HTTP 并发压测
python 研发/src/tools/perf_test.py --url http://127.0.0.1:8010/api/v1/query --concurrency 10 --duration 20

# JMeter（可选）
jmeter -n -t 优化/jmeter_mvp.jmx -l result.jtl
```

---

## 五、实测结果（2026-11-27，本机 CPU 实测）

| 指标 | 结果 | 说明 |
|---|---|---|
| 纯向量检索基线 Hit@3 | **78.1%** | 105 条黄金测试集，落在 78.0%±2.0% 目标区间 |
| 失败率 | 21.9% | 23 条失败样本 |
| 分类别 | 短码 100% / 多表 44% / 应急 70% | 多表与应急是主要短板 |
| 端到端时延 | 平均 1.69 s / P95 2.04 s | 满足 <8 s |
| Token | 输入 87,557 / 输出 27,728 | 抽取式后端，按字符估算 |
| 语义漂移专项 | 2/8（25%） | 位号 KM1、SB1 漂移；ERR04/ERR02 可被语义映射 |
| Badcase | 26 例 | ≥20 例要求达标 |
| HTTP 并发压测 | QPS 4.05，P95 1.33 s，错误率 0% | 5 并发×10s，CPU 推理 |

产物：
- 评测原始日志 [eval_results_raw.json](优化/eval_results_raw.json)
- 语义漂移专项 [drift_probe_results.json](优化/drift_probe_results.json)
- Badcase 池 [badcases_pool.jsonl](优化/badcases_pool.jsonl)
- 性能压测 [perf_results.json](优化/perf_results.json)
- 缺陷解剖报告 [WO-002-REPORT.pdf](优化/WO-002-REPORT.pdf) / [.md](优化/WO-002-REPORT.md) / [xlsx](优化/WO-002-badcases.xlsx)

## 六、验收对照

| 工单02 红线 | 完成情况 | 证据 |
|---|---|---|
| 链路连通、端到端 <8s | ✅ 平均 1.43s | HTTP 接口实测、白盒工作台 |
| 纯向量基线 78.0%±2.0% | ✅ 78.1% | `eval_results_raw.json` |
| ≥100 条黄金测试集，短码 ≥40% | ✅ 105 条，短码 47.6% | `测试/data/golden_qa_v1.jsonl` |
| ≥20 例 Badcase 完整上下文 | ✅ 26 例 | `badcases_pool.jsonl`、`WO-002-badcases.xlsx`、截图 |
| 三大缺陷量化占比 | ✅ 漂移 7.7% / 结构破碎 11.5% / 缺动作 80.8% | 报告第四章 |
| Streamlit 白盒工作台 | ✅ | `研发/src/app_mvp_debugger.py` |
| 自动化压测流水线 | ✅ | `研发/src/tools/eval_pipeline.py` |
| 部署脚本（安装/启动/停止） | ✅ | `部署/` |

## 七、已知边界

1. 本阶段是**通用 RAG 基线**，不实现黑话增强、混合检索、知识图谱与结构化诊断 Agent（工单03）。
2. `getLatestValues` 等 SCADA 联动不在本工单范围；MVP 无实时数据校验，这正是"缺陷三"的来源。
3. 无 API Key 时生成器自动降级为抽取式，回答质量低于基座模型，但链路与时延指标仍真实可测。
4. `hash` 嵌入后端仅用于离线可运行性保障，**其结果不得用于 78% 基线验收**。

## 八、迁移后验证与真实缺项（2026-11-30）

- 研发知识资产：`研发/data/knowledge_base/`（17份Markdown）；黄金集：`测试/data/golden_qa_v1.jsonl`（105条）。工单05跨引用须改为这两个实体位置；本次不修改05。
- `data/vectors.npz`、`data/index_meta.json` 是既有运行索引，`logs/`为运行日志，按约定原地保留；未复制或软链。后续生成的badcase与评测输出统一写入`优化/`。
- 多截图：已有`优化/badcase_screenshots/`七张静态白盒取证图片，不等于本次人工交互测试；当前没有迁移后人工操作工作台的新增截图。
- 自动化现有为pytest函数式单元测试（含加载、切块、裁判、离线pipeline）；不是unittest.TestCase/pyunit测试套件，pyunit专用验收尚缺。
- 性能：已有HTTP requests并发QPS脚本`研发/src/tools/perf_test.py`、历史`优化/perf_results.json`和`优化/jmeter_mvp.jmx`计划。README历史数值仅为既有记录，本次未执行JMeter，也不宣称有JMeter实测数值；迁移后在线压力与人工验收尚未重跑。
- 部署：`部署/install_env.sh`提供venv及可选`CONDA=1`分支、CUDA版PyTorch安装提示；有Linux shell安装与启停脚本。本次未安装conda/CUDA、未做GPU实测、未启动服务，不能视为这些环境均验收通过。

本次迁移验证：迁移前49项通过（1.77s），迁移后49项通过；两个工单合并计数。全部Python语法/≤300行、shell语法、120项实体移动清单验证通过。索引构建器读取既有索引、并发压测器mock响应重复运行通过（不代表真实HTTP压力测试，不作为QPS数值）。完整日志与清单位于外部备份`baseline/01-02-*`。
