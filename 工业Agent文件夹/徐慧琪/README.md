# 工业故障智能诊断管理工单

基于真实电气维保资料构建的工业设备故障智能诊断平台，包含统一前端、诊断 API、混合检索、结构化诊断六要素、LOTO 安全门禁与智能工单闭环。

## 目录结构

| 目录 | 内容 |
|---|---|
| `设计` | 技术组件、技术架构、流程图（Mermaid）、思维导图（Mermaid）、接口文档 |
| `研发` | Python 后端、统一前端、SQLite 持久化、检索与诊断核心代码 |
| `测试` | 单元测试、HTTP 集成测试、20 张真实浏览器截图、测试报告与证据记录 |
| `优化` | 检索缓存与融合参数、基准测试脚本、实测结果 |
| `部署` | Linux 安装、启动、停止、健康检查、部署验证脚本与环境变量示例 |

## 主要能力

- **真实知识来源**：直接读取 `Electrical-Equipment-Maintenance-System-main` 中的 50 个电气故障案例，每条结果保留文档来源与章节定位。
- **混合检索**：BM25 词汇召回与字符 n-gram 向量召回并发执行，通过 RRF 融合后重排，故障码做精确匹配保护。
- **结构化诊断**：输出故障分类、故障位置、严重等级、根本原因、维修步骤、安全措施六要素，并附带可溯源证据。
- **安全门禁**：高风险作业必须同时提供 LOTO 作业票和停电、验电、放电、挂接地线、挂牌上锁五步确认，否则诊断中断且禁止建单。
- **异常降级**：检索依赖不可用时明确返回 `DEGRADED`，证据为空、置信度为零，不生成无依据根因。
- **工单闭环**：幂等建单、显式状态机、乐观锁版本控制与完整状态审计。
- **输入防护**：请求体上限、指令注入拦截、基地数据隔离、静态路径穿越防护与安全响应头。

## 快速开始

```bash
# 启动服务（默认 127.0.0.1:8000）
python 研发/run.py

# 指定地址与端口
python 研发/run.py --host 0.0.0.0 --port 8000
```

启动后访问：

- 业务平台：`http://127.0.0.1:8000/index.html`
- API 联调验证台：`http://127.0.0.1:8000/verification.html`
- 健康检查：`http://127.0.0.1:8000/api/health`

核心运行仅依赖 Python 3.11+ 标准库；`研发/requirements.txt` 中的依赖仅用于自动化测试。

## 接口概览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康状态、案例数量与外部系统集成状态 |
| GET | `/api/v1/cases` | 故障案例列表与检索 |
| POST | `/api/v1/retrieve` | 混合检索，返回 Top-K 与通道分数 |
| POST | `/api/v1/diagnose` | 结构化诊断，返回六要素、证据与安全门禁 |
| POST | `/api/v1/workorders` | 幂等创建本地工单 |
| GET | `/api/v1/workorders` | 工单列表 |
| GET | `/api/v1/workorders/{id}` | 工单详情与状态审计 |
| POST | `/api/v1/workorders/{id}/transitions` | 工单状态迁移 |
| GET | `/api/v1/metrics` | 当前进程真实请求指标 |

完整字段、错误码与状态机定义见 `设计/接口文档.md`。

## 测试与截图

```bash
# 一键执行单元、HTTP 集成、Shell 语法与检索基准
python 测试/run_tests.py

# 重新生成 20 张真实浏览器截图（需先启动服务）
python 测试/capture_screenshots.py --base-url http://127.0.0.1:8000
```

当前结果：18 项自动测试全部通过；20 张截图来自真实 Edge 浏览器加载并执行页面，覆盖业务页面、成功诊断、混合检索、安全拦截、异常降级与真实建单。截图哈希与测试原始输出分别记录在 `测试/screenshot_manifest.json` 与 `测试/test_report.json`。

## 优化实测

```bash
python 优化/benchmark.py --rounds 5
```

结果写入 `优化/benchmark_result.json`，包含冷查询、缓存热查询延迟和 6 条回归集的 Hit@3。该指标仅代表小型回归集，不代表企业全量验收准确率。

## Linux 部署

```bash
bash 部署/install.sh              # 创建 Conda 环境
bash 部署/install.sh --with-cuda  # 有 NVIDIA GPU 时额外安装 CUDA Toolkit
bash 部署/start.sh                # 后台启动并等待健康检查
bash 部署/healthcheck.sh          # 校验健康接口
bash 部署/stop.sh                 # 优雅停止
bash 部署/verify.sh               # 部署后完整验证
```

环境变量示例见 `部署/.env.example`，其中不包含任何真实凭证。

## 运行边界

| 能力 | 状态 | 说明 |
|---|---|---|
| 本地诊断与检索 | 已实现 | 基于真实案例文本，结果可溯源 |
| SCADA 实时数据 | NOT_RUN | 页面演示值标注 MOCK，未连接实盘 |
| ERP 库存 | NOT_RUN | 未实时查询企业库存 |
| EAM 工单 | NOT_RUN | 工单写入本地 SQLite，未推送企业 EAM |
| 大模型与 GPU 推理 | NOT_RUN | 当前为可解释规则诊断，未加载模型权重 |

系统不会把未执行的外部集成标记为成功，也不会以缓存结果冒充实时数据。
