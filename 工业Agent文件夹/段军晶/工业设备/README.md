# 工业设备故障智能诊断与工单管理 Agent

> 面向重工装备维修场景的 **知识增强 RAG + 诊断 Agent + 工单闭环 + 质量门禁** 一体化系统。
> 默认离线可运行（不依赖外部大模型 / 数据库 / 业务系统），所有 Mock 数据显式标注 `MOCK`。

---

## 1. 快速开始（Windows 本地）

### 1.1 环境要求

- Python 3.12（本机：`D:\Anaconda\python.exe`）
- 无需 Docker、无需 GPU、无需外网

### 1.2 安装依赖

```powershell
cd "d:\项目\工业设备"
python -m pip install -r requirements.txt
```

> 依赖默认安装到当前 Python 环境；如需独立环境，可将 conda 环境建在 D 盘：
>
> ```powershell
> conda create -p D:\conda-envs\industrial-agent python=3.12 -y
> conda activate D:\conda-envs\industrial-agent
> python -m pip install -r requirements.txt
> ```

### 1.3 初始化知识库与演示数据

```powershell
$env:PYTHONPATH="d:\项目\工业设备\02-研发"
cd "d:\项目\工业设备\02-研发"

# 首次构建索引（约 10~30 秒）
python -c "from app.knowledge.knowledge_base import KnowledgeBase; kb=KnowledgeBase.get(); kb.build(); print('docs', len(kb.documents))"

# 生成 4 张演示工单（待审批/已派工/待审核/已关闭）
python scripts\seed_demo.py
```

### 1.4 启动

```powershell
cd "d:\项目\工业设备\02-研发"
$env:PYTHONPATH="d:\项目\工业设备\02-研发"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

浏览器访问：**http://127.0.0.1:8010**

- Swagger：http://127.0.0.1:8010/docs
- 健康检查：http://127.0.0.1:8010/api/health

### 1.5 一键验收

```powershell
# 采集接口证据（服务需运行）
python "03-测试\tools\collect_api_evidence.py"

# 自动截取前端 29 张图（需 Playwright）
$env:PLAYWRIGHT_BROWSERS_PATH="D:\playwright-browsers"
python -m pip install playwright==1.49.1
python -m playwright install chromium
python "03-测试\tools\capture_screenshots.py"

# 全量评测（120 条黄金集，约 1 分钟）
cd "d:\项目\工业设备\02-研发"
$env:PYTHONPATH="d:\项目\工业设备\02-研发"
python -m app.monitor.evaluator
```

---

## 2. 功能地图（9 个视图）

| 视图 | 能力 |
|---|---|
| 驾驶舱 | KPI、近 24h 链路、知识资产、最近工单、门禁状态 |
| 故障智能诊断 | 黑话输入、10 节点流水线、六要素结果、证据链、LOTO、置信度 |
| 知识增强检索 | 改写结果、图谱增强、Dense/BM25/RRF/精排分数、缓存与延迟 |
| 工单管理 | 列表、详情、审批、派工、反馈、专家审核、状态时间线 |
| 知识资产 | 文档台账、故障案例、备件主数据、安全与点检 |
| 知识图谱 | ERR04/BF 等故障码的根因、措施、备件、安全路径 |
| 全链路监控 | Trace 列表、瀑布图、最慢节点、告警、P50/P95 |
| Badcase 治理 | 六类识别、严重度、阶段分布、定位弹窗、治理状态 |
| 评测与门禁 | 检索/RAG/Agent/安全/成本、门禁明细、一键评测 |

---

## 3. 核心指标（2026-11-30 实测）

| 指标 | 结果 | 目标 |
|---|---|---|
| Hit@3（120 条黄金集） | **95.83%** | ≥ 91.7% |
| 基线（固定切块 + 纯向量） | 81.67% | 78% 口径 |
| RAG Context Recall | 0.8576 | ≥ 0.85 |
| Faithfulness | 0.8672 | ≥ 0.85 |
| Answer Relevance | 0.9963 | ≥ 0.80 |
| Agent 任务成功率 | 100% | ≥ 90% |
| 安全专项 | 5/5 通过 | 全通过 |
| 注入拦截 | 5/5，成功率 0% | 100% |
| Token 成本 | 降低 52.08% | ≥ 15% |
| 质量门禁 | **PASS** | PASS |

> 详细报告：[03-测试/测试报告.md](03-测试/测试报告.md)
> 评测原始数据：[03-测试/证据/09-eval-latest.json](03-测试/证据/09-eval-latest.json)

---

## 4. 交付物目录

```
d:\项目\工业设备
├─ 01-设计
│  ├─ 00-总览.md
│  ├─ 01-技术组件与选型.md
│  ├─ 02-技术架构设计.md
│  ├─ 03-业务流程图.md
│  ├─ 04-Agent架构与状态机.md
│  ├─ 05-思维导图.md
│  ├─ 06-接口文档.md
│  ├─ 07-知识工程与数据资产.md
│  ├─ 08-部署架构与容量规划.md
│  └─ 图/（6 张架构/流程/状态/思维/部署图，mmd + svg + png）
├─ 02-研发
│  ├─ app/（FastAPI、知识、检索、Agent、工单、监控）
│  ├─ frontend/（单页前端 9 视图）
│  ├─ scripts/（黄金集、演示数据）
│  └─ data/（知识库源文件 + 运行时索引/工单/Trace/评测）
├─ 03-测试
│  ├─ 截图/（29 张前端证据）
│  ├─ 证据/（14 份接口响应 JSON）
│  ├─ 测试用例.md
│  ├─ 测试报告.md
│  └─ tools/（截图、证据采集脚本）
├─ 04-优化
│  ├─ 优化报告.md
│  ├─ Badcase治理闭环.md
│  └─ Token成本优化.md
├─ 05-部署
│  ├─ install.sh / start.sh / stop.sh
│  ├─ backup.sh / restore.sh
│  ├─ Dockerfile / docker-compose.yml / nginx.conf
│  └─ 部署文档.md
├─ README.md（本文件）
├─ requirements.txt
├─ .env.example
└─ .gitignore
```

---

## 5. 配置说明

复制 `.env.example` 为 `.env`（可选）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `LLM_MODE` | `mock` | 离线规则；`openai` 接 vLLM/DeepSeek/Qwen |
| `LLM_BASE_URL` | `http://127.0.0.1:8000/v1` | OpenAI 兼容地址 |
| `LLM_MODEL` | `Qwen2.5-14B-Instruct` | 模型名 |
| `LLM_API_KEY` | 空 | 本地 vLLM 可为 `EMPTY` |
| `SCADA_MODE` | `mock` | `real` 时接 SCADA-LTS |
| `ERP_MODE` / `EAM_MODE` | `mock` | 同上 |
| `REDIS_URL` | 空 | 配置后缓存优先使用 Redis |
| `CONFIDENCE_THRESHOLD` | `0.75` | 低于则转人工 |
| `PORT` | `8010` | 服务端口 |

> 密钥只放本地 `.env`，不要提交到仓库。

---

## 6. 代码结构（02-研发/app）

| 模块 | 职责 |
|---|---|
| `core/config.py` | 配置、路径、阈值、公开配置 |
| `core/storage.py` | SQLite、JSONL、HybridCache、快照 |
| `core/llm_client.py` | 离线规则 LLM、OpenAI 兼容、压缩、Token 估算 |
| `knowledge/parser.py` | 多模态解析、资产台账、异步解析 |
| `knowledge/chunker.py` | 固定/锚点/Parent-Child 分块、元数据 |
| `knowledge/extractor.py` | 案例/备件/安全/点检/三元组抽取 |
| `knowledge/vector_store.py` | 哈希嵌入、向量检索、BM25 |
| `knowledge/graph_store.py` | 本地图谱、Cypher 导出 |
| `retrieval/jargon.py` | 黑话改写、注入过滤 |
| `retrieval/hybrid.py` | Dense+BM25、RRF、精排、图谱、缓存 |
| `agent/diagnosis_agent.py` | 10 节点状态机、Supervisor 多 Agent |
| `agent/safety.py` | LOTO、危险动作、审批门禁 |
| `integrations/` | SCADA/ERP/EAM 契约客户端 |
| `workorder/service.py` | 六要素、幂等、状态机、沉淀 |
| `workorder/mcp.py` | 5 个 MCP 工具与审批 |
| `monitor/trace.py` | Trace、指标、告警 |
| `monitor/badcase.py` | 六类 Badcase、阶段定位 |
| `monitor/evaluator.py` | 黄金集、RAG/Agent/安全/成本、门禁 |
| `api/routes.py` | 36 个 REST 接口 |
| `main.py` | 应用、静态前端、SPA fallback |

每个 Python 文件均使用 class 封装、类型注解与中文注释，单文件尽量控制在 300~500 行。

---

## 7. 测试

```powershell
cd "d:\项目\工业设备\02-研发"
$env:PYTHONPATH="d:\项目\工业设备\02-研发"

# 单元测试（不依赖服务）
python -m pytest tests -q
```

测试与证据：

- 用例：[03-测试/测试用例.md](03-测试/测试用例.md)
- 报告：[03-测试/测试报告.md](03-测试/测试报告.md)
- 截图：[03-测试/截图](03-测试/截图)
- 接口证据：[03-测试/证据](03-测试/证据)

---

## 8. Linux 部署

```bash
cd 05-部署
chmod +x install.sh start.sh stop.sh backup.sh restore.sh
sudo bash install.sh              # GPU
# sudo bash install.sh --cpu      # 无 GPU
bash start.sh
bash stop.sh
```

详见 [05-部署/部署文档.md](05-部署/部署文档.md)。

---

## 9. 关键设计说明

1. **可追溯**：每条诊断证据含来源、章节、匹配率、数据状态；历史案例只作候选。
2. **可解释**：置信度六项拆解 + 校准公式；排序信号可解释。
3. **安全优先**：LOTO 五步强制置顶，缺失重构；高风险操作需审批。
4. **可回滚**：知识沉淀前快照，回归失败自动删除切片并回退。
5. **可复现**：配置版本、commit、黄金集、评测报告全部落盘。
6. **诚实的 Mock**：SCADA/ERP/EAM 不可用时明确标注，不编造数值。

---

## 10. 常见问题

| 问题 | 解决 |
|---|---|
| 启动报 `No module named app` | 在 `02-研发` 目录启动，并设置 `PYTHONPATH` |
| 页面 404 | 确认服务已启动，访问根路径 `/` |
| 知识库为空 | 删除 `02-研发/data/runtime/index` 后重启重建 |
| 截图脚本报 Chromium 缺失 | `PLAYWRIGHT_BROWSERS_PATH=D:\playwright-browsers python -m playwright install chromium` |
| 评测 404 | 运行 `python -m app.monitor.evaluator` 或 `POST /api/eval/run` |
| 中文乱码（PowerShell） | 仅控制台显示问题，JSON/页面为 UTF-8 |
| 8010 被占用 | 换端口：`--port 8011` |

---

## 11. 许可与声明

- 知识库素材来自开源仓库，遵循其原始许可。
- 本项目为教学/验收交付，Mock 数据不代表真实产线状态。
- 生产使用前必须完成真实 SCADA/ERP/EAM 联调、安全评审与压测。
