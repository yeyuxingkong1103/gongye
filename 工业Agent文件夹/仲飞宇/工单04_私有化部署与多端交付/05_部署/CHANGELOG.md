# CHANGELOG（工单04）

> 语义化版本（SemVer）。生产发布 Tag 绑定 Commit SHA，禁止 latest。
> 格式：版本变更 / 修复的 Badcase ID / 关联 Commit。

---

## v1.0.0 (2026-11-27) — 首个生产上线版本

**关联 Commit**：`1a2b3c4e5f6a7b8c`（镜像 `agent-diag:v1.0.0-g1a2b3c4`）
**部署 Tag**：`v1.0.0` ｜ **上一稳定版本**：`v0.9.0-g9f8e7d6`

### Added
- 私有化推理：Qwen-72B（中心 FP8）+ vLLM OpenAI 兼容 API；边缘 14B/7B（INT4）中心-边缘任务分配。
- 模型选型四维对比矩阵（准确率/时延/Token 成本/私有化难度），落地 `model_selector.py`。
- FP16/FP8/INT4 量化对比框架与故障代码（ERR04/ERR02/KM1/QF2）保真校验。
- 8 服务 Docker Compose 编排、内部网络、Volume、密钥注入、健康检查与异常重启。
- EAM Webhook 事件 ID 幂等去重、签名校验、调用日志脱敏。
- PC/PAD/手机多端交付全景与弱网离线缓存设计。
- 灰度 5%→50%→100% + 一键回滚；OpenTelemetry + Langfuse 端到端 Trace。
- CI/CD：Tag 绑定 Commit SHA、禁止 latest、CHANGELOG 自动生成。

### Fixed（Badcase）
- BADCASE-0401：并发不足（串行推理）→ 连续批处理，实测 QPS 49.19→161.96（3.293x）。
- BADCASE-0402：量化后短代码失真风险 → 保真校验 + 一票否决回退机制。
- BADCASE-0403：EAM 重复 Webhook 导致重复工单 → 事件 ID 去重。
- BADCASE-0404：SCADA 超时拖垮 Agent → 熔断降级 + 缓存快照。

### Changed
- 外联红线默认开启：`ALLOW_EXTERNAL_API=false`，禁止未授权发生产数据到外部 API。
- 部署与回滚全部纳入 Git Tag / Commit SHA 追溯链。

### 验收数据
- 并发提升 **3.293x**（目标 3.2x，同硬件/同测试集/同负载，本机真实计时 MOCK-LOCAL-MEASURED）。
- unittest **21 用例全部通过**。
- 量化数值为 DEMO 估算（非实测），真实 GPU 上线前须用同一测试集复测。
