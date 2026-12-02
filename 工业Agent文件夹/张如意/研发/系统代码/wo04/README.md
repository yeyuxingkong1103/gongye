# 工单04 · 私有化部署、推理加速与多端交付

**一句话能力**：交付模型四维选型矩阵与中心-边缘路由、FP16/FP8/INT4 方案对比、8 服务 Docker Compose 静态校验、三区安全网络拓扑、PC/PAD/手机单文件前端、本地真实压测数字与 Git 联动的 CI/CD 灰度回滚配置。

**测试**：`10 passed in 4.29s`
（`python -m pytest wo04/tests -q --basetemp=pytest_tmp/wo04`，无 skip/xfail）

## 快速入口

- `GET /api/wo04/matrix`：3 模型四维打分 + 选型结论 + 量化方案 + 成本缓存
- `GET /api/wo04/docker`：8 服务配置校验 + daemon 探测 + 诚实状态
- `GET /api/wo04/network`：三区拓扑 / 白名单 / Token / 熔断 / Webhook / 脱敏
- `GET /api/wo04/multiterminal`、`/loadtest`、`/cicd`、`/analysis`
- `POST /api/wo04/chat`：统一对话入口（平台自动挂载）

## 选型结论（设计评估，非实测）

中心选 **Qwen2.5-72B-Instruct**（准确率权重 0.50 时加权 4.23 最高，开源可完全私有化）；边缘选 **GLM-4-9B + Qwen2.5-14B 兜底**（时延/成本权重下 4.27 最高）。DeepSeek 官方 API 属外部服务，生产数据禁止外发，仅保留本地权重备选。

## 压测真实数字（本地模拟口径）

100 请求/并发 10：平均 **10.055ms**、p95 **51.075ms**、吞吐 **940.21 req/s**、Token 速度 **3183.5 tok/s（模拟生成口径）**。并发 50/100 档见 `data/artifacts/wo04_loadtest.json`。**并发提升 3.2 倍：未验证**（无同硬件优化前基线）。

## 降级清单

- ❌ Qwen-72B/vLLM 真部署、GPU 显存/利用率/首 Token 时延：本机 RTX4060 8GB，未实测；矩阵数字均为设计值。
- ❌ FP16/FP8/INT4 量化前后对比与短码保真：未实测，不得因量化丢 LOTO/故障码/关键参数。
- ❌ Docker 起容器、离线部署验证、备份恢复实测：daemon 未启动，仅 YAML 结构校验 + `docker compose config -q`。
- ❌ 真实 SCADA/ERP/EAM 集成、HTTPS/IAM 实战、越权测试：无 Java/Maven 与客户授权，全部标 MOCK。
- ❌ 语音/拍照/二维码设备能力、多端商店上线：前端按钮占位，未实测。
- ❌ CI 执行、灰度 5%→50%→100%、回滚演练：无 runner/生产流量，仅交 workflow 与记录模板。
- ✅ 数据不出内网 / 未授权不调外部 API：已写入红线与文档，无外部 API 调用代码。

## 文档与产物

- `docs/01-设计与实现.md`（8 章）、`docs/02-测试结果.md`（真实 pytest 输出 + 诚实清单）
- `docs/03-部署手册.md`、`docs/04-运维手册.md`（含从 Tag 构建 / 查线上 Commit / 回滚）
- `data/artifacts/wo04_{analysis,docker_check,loadtest,cicd}.json`
- `docker/`（8 服务 Compose + 4 Dockerfile + 5 脚本 + nginx + `.env.example`）
- `ci/ci.yml`（复制到 `.github/workflows/ci.yml` 生效）、灰度/回滚/CHANGELOG 模板

## 2026-12-01 补强

- **EAM Webhook 落地实现**：`src/webhook.py`（HMAC-SHA256 验签 + event_id 幂等去重），
  平台路由 `POST /api/wo04/webhook/eam`、`GET /api/wo04/webhook/demo`；
  演练证据 `data/artifacts/wo04_webhook_demo.json`（首次 ACCEPTED / 重复 DUPLICATE /
  篡改签名 401 / 缺 event_id 400 / 实际只落库 1 条）。
- **CI 可执行**：根目录 `.github/workflows/quality-gate.yml` 与本地执行器 `scripts/run_ci.py`
  （compileall → 9 工单全量回归 → 质量门禁），本地实测 PASS。
- **测试**：10 → 13 passed。
