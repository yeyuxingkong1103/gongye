# 工单04 研发模块说明（02_研发）

> 五段式：设计 → **研发** → 测试 → 优化 → 部署
> 所有模块：class 封装、详细中文注释、类型注解、单文件 < 300 行。
> 无 GPU / 无真实 SCADA-ERP-EAM 环境下以 Mock 运行，数据真实性见 `00_工单说明.md`。

---

## 一、模块与类职责

| 文件 | 核心类 | 职责 | 对应任务 |
|---|---|---|---|
| `config.py` | `DeploymentConfig` / `ModelSpec` / `ConfigProvider` | 版本、镜像 Tag、外联红线开关、模型规格、量化 DEMO 数据、灰度门槛集中管理 | 任务1/5 |
| `model_selector.py` | `ModelSelector` | 模型选型四维矩阵（准确率/时延/Token 成本/私有化难度）加权打分 + 中心-边缘复杂度路由 | 任务1 |
| `inference_gateway.py` | `InferenceGateway` | vLLM 代理、OpenAI 兼容 `/v1/chat/completions`、结果缓存、Token 成本与节省额计量 | 任务1 |
| `quantization_benchmark.py` | `QuantizationBenchmark` | FP16/FP8/INT4 对比、DEMO 数据标注、真实测量接入点、故障代码保真校验 | 任务1 |
| `deployment_orchestrator.py` | `DeploymentOrchestrator` | 8 服务 Compose 生成、健康检查与连续失败重启、备份/恢复清单 | 任务2 |
| `webhook_handler.py` | `WebhookHandler` | EAM Webhook 签名校验、事件 ID 幂等去重、日志脱敏、审计留痕 | 任务3 |
| `gray_release_manager.py` | `GrayReleaseManager` | 5%→50%→100% 灰度放量、指标门禁、一键回滚与审计 | 任务5 |

---

## 二、关键类调用关系

```
ConfigProvider ──> ModelSelector ──> InferenceGateway ──> OpenAI 兼容响应
       │                  │                 │
       │                  │                 └──> Redis 缓存(dict模拟) + 成本计量
       ├──> QuantizationBenchmark (DEMO 数据 + 保真校验 + measure 实测入口)
       ├──> DeploymentOrchestrator (Compose / 健康检查 / 备份恢复)
       └──> WebhookHandler (幂等 + 脱敏)   GrayReleaseManager (灰度 + 回滚)
```

---

## 三、运行方式（本机可运行，无需 GPU）

```bash
cd 工单04_私有化部署与多端交付/02_研发

# 1) 查看模型选型矩阵与结论
python -c "from model_selector import ModelSelector; s=ModelSelector(); [print(r) for r in s.matrix()]; print(s.conclusion())"

# 2) 运行推理网关（含缓存命中与成本计量）
python -c "from inference_gateway import InferenceGateway; g=InferenceGateway(); print(g.infer('ERR04 变频器过温','REQ-1')); print(g.infer('ERR04 变频器过温','REQ-2')['cache_hit']); print(g.stats())"

# 3) 量化方案对比（DEMO 数据，明确非实测）
python -c "from quantization_benchmark import QuantizationBenchmark; print(QuantizationBenchmark().compare())"

# 4) 生成 Compose 配置
python -c "from deployment_orchestrator import DeploymentOrchestrator; print(DeploymentOrchestrator().generate_compose())"

# 5) 全套单元测试
cd .. && python -m unittest discover -s 03_测试 -v
```

---

## 四、容器与 CI/CD 配置

| 文件 | 说明 |
|---|---|
| `docker-compose.yml` | 8 服务编排：Nginx/FastAPI/LangGraph/vLLM/Milvus/Neo4j/Redis/MySQL；内部网络 `internal: true` 禁止公网出站；Volume 持久化；`.env` 密钥注入；健康检查 |
| `Dockerfile` | 多阶段构建、非 root、锁定依赖、健康检查；镜像 Tag 由 CI 注入 `v1.0.0-g<commit前7位>` |
| `ci-cd.yml` | GitHub Actions：push/PR 触发 ruff/black/unittest；Tag 触发镜像构建（绑定 Commit SHA、禁 latest）→ CHANGELOG → 灰度 5%→50%→100%，失败自动回滚 |

---

## 五、数据边界声明（重要）

- `quantization_benchmark.py` 中的 `QUANTIZATION_DEMO` 来自公开资料/算法估算，字段 `source` 明确标注 `非实测`；
  真实 GPU 上调用 `measure(scheme, vllm_client)` 方可产出实测数据。
- `inference_gateway.py` 使用内存 dict 模拟 Redis 缓存与 Mock 推理答案，**不连接任何外部 API**；
  `ConfigProvider.assert_no_external_api()` 在任何推理前强制校验红线。
- 性能数据由 `03_测试/bench_local.py` 在本机真实运行测得，标注 `MOCK-LOCAL-MEASURED`。
