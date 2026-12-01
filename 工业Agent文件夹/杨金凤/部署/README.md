# 部署目录 · 工业设备故障智能诊断与工单管理 Agent

> 工单04【部署真实上线型】交付物索引。把工单03研发的 Agent 部署到工厂私有化生产环境：本地大模型推理、GPU 加速、Docker 容器化、全栈集成、多基地访问、PC/PAD/手机多端、弱网离线、监控备份与恢复。

---

## 1. 一键启动速查

```bash
cd 部署

# 首次：复制模板并填写真实配置（密钥留在部署机，禁止提交 Git）
cp .env.example .env

# 启动 / 停止 / 重启 / 健康检查
bash scripts/start.sh
bash scripts/stop.sh
bash scripts/restart.sh
bash scripts/healthcheck.sh

# 备份 / 恢复（恢复前请确认已有备份）
bash scripts/backup.sh
bash scripts/restore.sh [备份目录]
```

访问地址：`http://localhost:80`（网关端口由 `.env` 的 `HTTP_PORT` 决定）。
Windows 用户可在 Git Bash 中运行上述命令；脚本均已设置可执行权限。

---

## 2. 目录索引

| 文件 | 作用 |
|---|---|
| `README.md` | 本文件：索引、交付清单、速查 |
| `Dockerfile` | FastAPI 业务后端镜像（Python 3.11-slim、非 root、健康检查） |
| `docker-compose.yml` | 6 服务编排：agent-api / qdrant / neo4j / redis / mysql / nginx |
| `nginx.conf` | 反向代理 `/api`、静态前端、gzip、超时、日志 |
| `.env.example` | 环境变量模板（占位符，禁止提交真实密钥） |
| `requirements.txt` | 锁定版本核心依赖 |
| `scripts/` | 6 个一键脚本（start/stop/restart/healthcheck/backup/restore） |
| `.github/workflows/ci.yml` | 质量门禁 + Tag 构建（镜像绑定 Commit SHA，禁止 latest） |
| `01-私有化推理与模型选型矩阵.md` | 模型选型四维打分、FP16/FP8/INT4 对比、中心-边缘分配、vLLM 配置 |
| `02-容器化与离线部署手册.md` | 服务职责、内部网络、Volume、密钥注入、离线部署验证 |
| `03-接口集成与网络安全.md` | 网络拓扑、接口权限、HTTPS、Token 生命周期、降级、Webhook 幂等、日志脱敏 |
| `04-多端应用交付方案.md` | PC/PAD/手机分工、语音/拍照/二维码、弱网离线、权限隔离 |
| `05-性能压测与安全上线验收.md` | 并发方案、指标表、安全测试、灰度回滚、部署清单 |
| `06-运维手册.md` | 日常巡检、备份恢复、版本追溯、回滚、Git 操作 |

---

## 3. 交付清单核对

- [x] Dockerfile：Python 3.11-slim、锁定依赖、非 root 用户、HEALTHCHECK、uvicorn 启动
- [x] docker-compose.yml：6 服务、内部网络、Volume 持久化、`${VAR}` 环境变量、healthcheck、depends_on、裁剪注释
- [x] nginx.conf：`/api` 反代、静态前端、gzip、超时、日志脱敏提示
- [x] .env.example：模型端点/DB 密码/密钥占位，标注"禁止提交真实密钥"
- [x] requirements.txt：numpy / pymupdf / fastapi / uvicorn 锁定版本
- [x] scripts/：6 个一键脚本，bash 语法正确，Git Bash 可运行
- [x] ci.yml：push/PR 静态检查+单测；Tag 构建绑定 commit SHA 前 7 位；禁止 latest
- [x] 文档 01：模型选型矩阵、量化对比、中心-边缘、vLLM、健康检查/重启
- [x] 文档 02：容器化与离线部署
- [x] 文档 03：接口集成与网络安全
- [x] 文档 04：多端应用交付
- [x] 文档 05：压测与安全上线验收
- [x] 文档 06：运维手册（含 Git 章节）
- [x] README.md：索引与速查

---

## 4. 前置条件

1. 工单03各模块（03-1~03-4）已验收并打 Tag；生产发布使用语义化 Tag（如 `v1.0.0`）。
2. Docker Engine + Compose v2；GPU 服务器与内网 vLLM 推理服务就绪。
3. 模型权重、知识库版本已通过内网介质导入，版本写入 `.env`（`MODEL_VERSION` / `KB_VERSION`）。
4. SCADA/ERP/EAM 集成：取得客户授权与接口文档；未授权前使用 Mock 并标注 `INTEGRATION_MODE=mock`。

---

## 5. 三条必须遵守的红线

1. **数据不出内网**：禁止把生产故障数据、SCADA/ERP/EAM 数据、模型权重发到外部；`VLLM_BASE_URL`、可观测端点必须指向内网地址。
2. **禁止明文密钥**：密码/Token 用 `${VAR}` 占位，由部署机或 KMS 注入；`.env` 与 `backups/` 禁止入 Git。
3. **Mock 必须标注、性能不得编造**：无真实环境用 Mock 并在验收中显著标注，不得认定为真实生产集成；所有性能数字标注"设计目标/待测"，实测数据来自同硬件/同测试集/同负载测试。
