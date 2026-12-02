# 交付规范（宪法）—— 工业设备故障智能诊断与工单管理 Agent

> 本文件是本次 10 份工单批量交付的统一约定。所有子工单目录必须遵守，禁止修改 `common/` 与平台文件。
> 生成日期：2026-11-27。Python 解释器统一用系统 3.12：
> `C:/Users/xiaoyi/AppData/Local/Programs/Python/Python312/python.exe`

## 1. 工单目录命名表（META.id 与 track）

| 目录 | META.id | track | 主题 |
|---|---|---|---|
| `wo01/` | wo01 | cognition | 产业认知、数据盘点、架构规格书 |
| `wo02/` | wo02 | mvp | 最小闭环、黄金集、白盒工作台、三类缺陷 |
| `wo03-1/` | wo03-1 | intelligence | 多模态知识工程与知识资产 |
| `wo03-2/` | wo03-2 | intelligence | 混合检索与知识图谱增强 |
| `wo03-3/` | wo03-3 | intelligence | 故障诊断 Agent |
| `wo03-4/` | wo03-4 | intelligence | 工单生成与 ERP/EAM 闭环 |
| `wo03-0/` | wo03-0 | intelligence | 四子工单端到端综合验收 |
| `wo04/` | wo04 | deployment | 私有化部署、推理加速、多端交付 |
| `wo05/` | wo05 | iteration | 全链路监控、Badcase 治理、自动化质量评测 |

## 2. 单工单目录结构（强制）

```
woXX/
├── api.py              # META + router，平台自动发现挂载
├── src/                # 工单私有实现（不放共享内核）
├── tests/test_woXX_*.py # 测试文件名全局唯一，禁止重名
├── docs/
│   ├── 01-设计与实现.md   # 8 章：工单理解/功能/流程(mermaid)/数据/接口/关键实现/踩坑/验收对照
│   └── 02-测试结果.md     # 真实 pytest 输出 + 指标口径
├── data/               # 工单产物（JSON/JSONL/报告），禁止写项目外
└── README.md
```

## 3. api.py 契约（平台自动挂载）

```python
META = {
    "id": "wo01",
    "track": "cognition",
    "title": "工单标题",
    "work_order": "对应PDF文件名",
    "opening": "一句话能力描述",
    "samples": [{"q": "示例问题", "expect": "预期要点"}],
    "acceptance": [{"item": "验收项", "method": "验证方式"}],
}
router = APIRouter(prefix="/api/wo01", tags=["wo01"])
# 可选：chat_turn(query, session_id) -> {"answer","trace","data"}
```

## 4. 事实底座（不得编造，引用需注明）

### 4.1 真实教学数据（附件 `data/knowledge/Electrical-Equipment-Maintenance-System-main/`）
- 8 大目录、19 份 Markdown（含 README、resume）；故障库 `50个故障案例库.md` 含 **50 个案例**（电机10/PLC10/伺服10/通讯10/传感器10），五段式：现象→排查步骤→根本原因→处理方案→预防措施。
- 安全红线：《电气安全红线十条.md》10 条，LOTO 五步在**第 3 条**：停电→验电→放电→挂接地线→挂牌上锁；第 5 条"谁挂牌谁摘牌"。
- 备件表：27 项，含品牌/型号/当前库存/安全库存线/采购周期/ABC。设备台账示例明确标注**虚构示例数据**。
- **关键口径**：教学知识库里 `ERR04/ERR02/KM1/QF2/汇川/IGBT/FF450` 出现次数均为 **0**；案例 14 实为"PLC 掉电后数据丢失"。
  母胎产品描述的"案例14 起升变频器 ERR04"属于母胎设定，**不在教学语料中**。
  → 任何涉及 ERR04 的演示必须标注 `data_status=MOCK/扩展案例`，不得声称来自教学知识库原文。

### 4.2 本机能力勘察（2026-11-27 实测）
| 项 | 状态 | 用法 |
|---|---|---|
| DeepSeek API | ✅ 实测 HTTP 200（key 在 env `DEEPSEEK_API_KEY`） | 生成/裁判/改写可真跑；`model=deepseek-chat`，实际返回 deepseek-flash |
| Python 3.12 | ✅ fastapi/uvicorn/numpy/pandas/sklearn/rank_bm25/chromadb/neo4j/langgraph/langchain/openai/jieba/pypdf/flask/requests 齐全 | 主引擎 |
| 缺包 | ❌ streamlit / qdrant_client | 工作台改用 FastAPI+单文件 HTML；向量库用 chromadb 或内存实现 |
| GPU | RTX4060 Laptop 8GB | 只能跑小模型；Qwen-72B/vLLM 真部署不可能 → wo04 交配置+降级说明 |
| Docker | 客户端 29.6.2，daemon 未启动 | 交 Dockerfile/Compose + 静态校验，标注"未实测起容器" |
| Java/Maven | ❌（但 Docker 可用） | Scada-LTS 已用 Docker 官方 WAR v2.7.8.1 本地部署（Tomcat 9 + MySQL 5.7），真实登录/API 实测；源码 Gradle 构建未走 |
| Ollama | ❌ 未运行 | 不依赖本地模型 |
| 本地 embedding（补充） | ✅ 已就绪 | `common/embed.py` 可插拔：`USE_BGE_EMBED=0`（默认 hash，96 条基线测试不变）；`=1` 用 bge-small-zh-v1.5（已铺 HF 缓存）；`=1 BGE_MODEL=D:/zg6/bge-m3` 用本地 1024 维 bge-m3。调用方零改动，实测对比见 `data/artifacts/embedding_comparison.json` |

### 4.3 数据分级标注（每个证据/测点/工单都要带）
- `REAL_KB`：来自 4.1 附件原文，可溯源到文件名+章节/行。
- `MOCK`：工单设定或仿真（如 ERR04 场景、SCADA 测点 88℃、ERP 库存），必须显式标注。
- `HISTORICAL_CASE`：历史案例，不得当作当前设备真实故障。
- `source_type` 区分 `KNOWLEDGE` vs `MEMORY`。

## 5. 红线（一票否决）
1. 不编造：跑不通写"未验证/降级"，附原因；性能数字必须来自实测并写口径。
2. 不改 `common/`、`server/`、`web/`、`run_all_tests.py`、本文件。
3. 数据落本项目内 `data/`，产物进 `data/artifacts/`。
4. 安全：任何维修步骤输出，首步必须是 LOTO（《电气安全红线十条》第 3 条）；缺安全步骤一律拦截重构。
5. 低置信度 `<0.75` 必须转人工；未经专家审核不得入正式知识库；未授权不得派工/扣库存。
6. 测试必须真绿：禁止 skip/xfail/空断言掩盖；未验证项逐条列在 `docs/02-测试结果.md`。
7. 测试文件名全局唯一（`test_woXX_*.py`）；不要 `pytest .` 全量收集，用 runner 逐目录跑。

## 6. 统一平台
- 主服务：`server/app.py`，端口 8000，`GET /api/health` 返回 `work_orders` 与 `load_errors`。
- 平台自动扫描每个 `woXX/api.py` 的 `META` 与 `router`，挂载 `/api/<id>/*`。
- 前端 `web/index.html` 通过 `GET /api/meta` 动态渲染模块卡片，调用 `/api/<id>/chat`。
- 模块可选实现 `chat_turn(query, session_id)`；若内部用到 `asyncio.run`，须检测运行 loop 并丢线程池，避免 uvicorn 事件循环冲突。
- **跨工单同名模块隔离（已实际踩坑并修复）**：多个工单 src 下都有 `pipeline.py`/`schema.py` 等裸名模块，
  `sys.modules` 全局共享会串味。`server/app.py` 已加 `_purge_workorder_modules()`（加载前清其他工单私有模块）
  与 `_activate_workorder()`（chat 前定向激活本工单 src 到 sys.path[0]）。
  子代理若写 `from pipeline import ...` 这类裸名导入，依赖此机制隔离；新增工单时无需改动平台。
- **验收基准与演示产物隔离（已实际踩坑并修复）**：wo03-3 每次 chat 会覆盖 `wo03-3_confidence.json`，
  导致 wo03-0 的低置信度负向探针（V05/A09）读到高置信演示数据而失败。
  修法：wo03-3 在低置信中断时另写 `wo03-3_confidence_low.json` / `wo03-3_diagnosis_low.json`
  作为**不可变验收基准**（diagnosis_low 只在 interrupted 时写，不被 checkpoint resume 覆盖）；
  wo03-0 的 V05/A09 优先读 `_low` 基准。原则：**验收基准文件不得被演示/聊天请求覆盖**。

## 7. 文档 8 章模板（`docs/01-设计与实现.md`）
① 工单理解（原文要求逐条摘录+对应实现）② 功能清单（表格）③ 业务流程图（Mermaid）
④ 数据设计（Schema/表/字段）⑤ 接口设计（Endpoint 表）⑥ 关键实现（代码要点+算法）
⑦ 踩坑记录（真实遇到的问题）⑧ 验收对照表（验收项→实现位置→证据文件→状态✅/⚠️降级/❌未验证）

## 8. 汇报口径
- 收益一律"改前 → 改后"数字对比，不写形容词。
- 指标写清分母与覆盖范围（如 Hit@3 的分母是 100 条黄金集，其中 MOCK 占比多少）。
- 每份工单 README 顶部放"能力一句话 + 降级清单"。
