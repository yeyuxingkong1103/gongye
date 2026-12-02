# 发布记录（v1.0-release）

| 项 | 内容 |
|---|---|
| 版本 Tag | **v1.0-release**（annotated，tag object 4adfe33） |
| 发布 Commit | **59f0abcfdccdf34935be98e123079c9855d53fe8** |
| 发布时间 | 2026-12-01 09:11:27 +0800 |
| 操作人 | 本地交付（工业智能诊断交付） |
| 环境 | Windows 11 + Python 3.12；无 Docker daemon / 无 GPU 72B |
| 发布前检查 | 9/9 回归、118 断言；质量门禁 PASS；本地 CI PASS；no-secrets 0 命中 |
| 发布后复测 | 9/9 通过；门禁 PASS（Context Recall 0.7683 / Faith 1.0 / Relevance 0.4283；安全 6/6） |
| 版本绑定 | `wo03-1/manifest.json` commit_sha=59f0abc；`wo05_eval_report.json` commit_sha=59f0abc |
| 部署物 | 代码+配置+报告；容器镜像未构建（daemon 未启动，方案与脚本已交付） |
| 回滚 | `git checkout <上一 Tag>` + `wo04/docker/scripts/restore.sh`；详见 wo04/docs/04-运维手册.md |
| 已知限制 | Scada-LTS/Docker/GPU/真实数据库/GitHub 云端 CI 未实测，已在总报告列明 |

## v1.1.0 正式栈升级（2026-12-01）

| 项 | 内容 |
|---|---|
| Tag | **v1.1.0** |
| 合并提交 | a16b8b9（PR #14） |
| 变更 | 工单02 补全 bge-large-zh-v1.5 权重（1.24GB，SHA256 校验）→ Milvus Lite HNSW/COSINE → 真实 DeepSeek 调用留证 |
| 指标 | Hit@3 **0.78（78/100，78±2 区间内）**；严格 0.62；失败 22%；p50 59.21ms |
| 验证 | wo02 13 项、全量 121 项、门禁 PASS、本地 CI PASS |
| 说明 | Milvus Lite 为官方嵌入式，非独立集群；批量指标只评检索，LLM 证据单独归档 |

## v1.2.0 结构重排 + 2026-12-02 前端补拍与环境复测

| 项 | 内容 |
|---|---|
| Tag | **v1.2.0**（ad29d61）：五阶段目录重排（设计/研发/测试/优化/部署） |
| 本日修复 | 平台总览部署文案兼容 daemon 启停两态；wo05 门禁问答返回真实门禁结果（回归补断言，121 项口径保持） |
| 前端截图 | Playwright 19 张：平台 5 面板 + 9 模块路由问答 + 白盒 2 + 多端 2 + 总入口，见 `测试/截图证据/平台与多端-20261202/` |
| 环境复测 | Docker 29.6.2 运行中；Scada-LTS/MySQL 容器运行，5 测点 API 200（虚拟数据源 MOCK）；工单04 8 服务 Compose 未执行 up |
| 工单02 复测 | 黄金集短码类补 5 条真实短码（ERR02/ERR04/KM1/QF2/BF红灯）；Hit@3 **0.78** 保持，严格 **0.61**（短码严格 37/40）；缺陷报告重出 30 例，`badcases_pool.jsonl` 30 条 |
| 回归 | 9/9 目录、121 项测试通过；质量门禁 PASS |
| GitHub 同步 | 已推送共享仓库 `yeyuxingkong1103/gongye` → `工业Agent文件夹/张如意`（五阶段结构 + 截图 + 修复） |
