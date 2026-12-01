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
