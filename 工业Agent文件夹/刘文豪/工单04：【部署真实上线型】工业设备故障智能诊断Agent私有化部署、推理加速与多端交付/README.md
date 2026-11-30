# 工单8（04）：私有化部署、推理加速与多端交付

将工单03 系统落地私有化生产环境：vLLM 本地推理 + 中心/边缘模型协同、Docker 编排（可选）、接口集成与容错、多端交付、压测与上线。

> ⚠️ **Docker 说明**：本工单提供了完整的 `docker-compose.yml / Dockerfile / nginx.conf`，但**未执行 Docker**。是否启用 Docker 由你决定——不启用时用 `install.sh + start.sh` 本地模式即可。

## 目录
| 目录 | 内容 |
|---|---|
| `设计/` | 设计说明、流程图、思维导图、接口文档 |
| `研发/src/` | `model_router.py`（选型/vLLM/量化/中心边缘）、`resilience.py`（重试/熔断/降级）、`ops.py`（审计/Webhook/备份）、`gateway.py`（OpenAI 兼容网关） |
| `测试/` | pyunit（13 用例）、人工测试、截图、JMeter 与压测 |
| `优化/` | 优化报告 |
| `部署/` | install/start/stop/backup + Dockerfile + docker-compose + nginx |

## 快速开始
```bash
python 测试/run_tests_and_report.py    # 13 用例 + 截图
python 测试/性能压测/perf_test.py       # QPS/时延
uvicorn 研发.src.gateway:app --port 8100

# 生产（Linux）
FARMIND_CUDA=1 FARMIND_VLLM=1 bash install.sh
bash start.sh                    # 本地模式
# USE_DOCKER=1 bash start.sh     # Docker 模式（需你确认）
```

## 验收（实测 / 说明）
| 项 | 结果 | 说明 |
|---|---|---|
| 单测 | 13/13 | 含 Docker 资产存在性 |
| 模型选型 | 中心 Qwen2.5-72B / 边缘 Qwen2.5-7B | 四维加权 |
| 量化估算 | 72B：FP16 144G / FP8 72G / INT4 36G | 显存估算 |
| 路由 | 低复杂度→边缘，高→中心 | 6 条样例 |
| 容错 | 重试/熔断/降级实测 | 单测 |
| 审计 | 密钥脱敏 | 单测 |
| Webhook | event_id 幂等 | 单测 |
| 备份恢复 | tar 备份/恢复 | 单测 |
| 网关闭环 | OpenAI 兼容 | 截图06 |
| Mock 并发 | QPS 1.1万→1.37万（1.24x） | 真实 3.2x 需 GPU vLLM 回填 |

## 环境
`D:\an\envs\rag`。真实 vLLM/Qwen 需 GPU 服务器，性能数据须实测回填（禁止编造）。
