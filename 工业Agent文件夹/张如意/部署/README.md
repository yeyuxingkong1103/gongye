# 部署阶段 · 容器化、多端、前端与上线运维

本目录负责“让系统跑在工厂内网、多端可用、可监控、可回滚”。

## 目录

| 目录 | 内容 |
|---|---|
| `启动前端/` | 一键启动统一平台(8000)、工单02白盒(8501)、工单04多端(8001)，以及总入口页 |
| `Docker/` | 8 服务 Docker Compose、Dockerfile、Nginx、依赖锁、启停/健康/备份/恢复脚本 |
| `多端页面/` | PC/PAD/手机响应式单文件页面 |
| `部署与运维手册/` | 部署手册、运维手册、设计与测试说明 |
| `Webhook与CI/` | EAM Webhook 幂等证据、压测、质量门禁接入 CI、GitHub Actions workflow |
| `发布记录/` | v1.0 / v1.1.0 发布记录、灰度记录、回滚演练、CHANGELOG 模板 |

## 启动前端

双击 **`启动前端/启动全部前端.bat`**，等待约 20 秒：
- 统一平台：http://localhost:8000/
- 工单02 白盒：http://localhost:8501/（bge-large + Milvus + 真实 DeepSeek，首次加载约 15~30 秒）
- 工单04 多端：http://localhost:8001/
- 总入口：`启动前端/总入口.html`（自动打开）

停止：双击 `启动前端/停止全部前端.bat`。

## 上线要点

- 数据不出内网；模型/知识库/数据库都在内网；镜像 Tag 绑定 Commit，禁用 latest。
- 分支映射：develop→测试、release/*→预发、main Tag→生产；灰度 5%→50%→100%；一键回滚。
- Webhook：HMAC-SHA256 验签 + event_id 幂等；重复投递只应用一次。
- 质量门禁：RAG 三指标 + Agent 三率 + 安全专项；未通过阻断合并/发布。

## 诚实边界

- Docker daemon 未启动，Compose/Dockerfile 仅做静态校验，未实测起容器。
- Scada-LTS 本地部署（无 Java/Maven）、Qwen-72B/vLLM/3.2 倍 GPU 性能、独立 Milvus/Qdrant 集群、真实 MySQL/MongoDB/Redis/Neo4j、MinerU/Qwen-VL、云端 GitHub Actions、应用商店上架均未实测，已在总验收报告注明。
- 工单02 使用 Milvus Lite 嵌入式（HNSW/COSINE 已实测），非独立集群。
