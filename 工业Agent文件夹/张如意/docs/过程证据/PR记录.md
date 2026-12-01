# PR / 合并记录（本地 Git flow）

> 诚实声明：本机无 GitHub 远端与凭据，PR 以 `--no-ff` 合并提交 + 评审记录模拟；合并命令与验证结果真实执行。

| PR | 源分支 | 目标 | 内容 | 合并提交 | 验证 |
|---|---|---|---|---|---|
| #1 | feature/01-cognition | develop | 工单01 母胎解构/资产盘点/契约/四件套 | 4733f4a | pytest wo01（11） |
| #2 | feature/02-mvp | develop | 工单02 MVP RAG/黄金集/白盒/缺陷报告 | 83ac343 | pytest wo02（10）+ 截图 |
| #3 | feature/03-1-knowledge | develop | 工单03-1 锚点切块/图谱/manifest/快照 | 976fdcc | pytest wo03-1（9）+ 回滚哈希 |
| #4 | feature/03-2-retrieval | develop | 工单03-2 混合检索/图谱增强/配置化 | ca7c4ab | pytest wo03-2（17） |
| #5 | feature/03-3-agent | develop | 工单03-3 诊断 Agent/安全/多 Agent | bb03895 | pytest wo03-3（17） |
| #6 | feature/03-4-workorder | develop | 工单03-4 工单闭环/MCP/契约/迁移 | cb79c23 | pytest wo03-4（14） |
| #7 | feature/03-0-e2e | develop | 工单03-0 15 动作综合验收 | ce1dae7 | pytest wo03-0（10） |
| #8 | feature/04-deployment | develop | 工单04 部署/多端/压测/Webhook | 7b80e54 | pytest wo04（13） |
| #9 | feature/05-quality | develop | 工单05 Trace/Badcase/评测/门禁 | 6edcaae | pytest wo05（17） |
| #10 | chore/git-hygiene | develop | 数据库文件移出 Git 索引 | ed1840f | git status 干净/no-secrets |
| #11 | feature/ci-quality-gate | develop | CI workflow + 本地执行器 | 43f8bf6 | scripts/run_ci.py PASS |
| #12 | fix/verify-gate | develop | 回归入口/Schema 转义/真实 Git SHA | aae2a37 | wo03-4+wo05 回归 |
| #13 | docs/final-evidence | develop | 最终报告、评测产物与过程证据 | 4458ae2 | 全量回归 + CI + 门禁 |
| #release | develop | main | v1.0 发布合并 | 59f0abc | 发布后 9/9 + 门禁 PASS |
| #14 | feature/02-official-stack | main | 工单02 正式栈 bge-large + Milvus Lite | a16b8b9 | wo02 13 项 + 全量 121 项 + 门禁 PASS |

## 合并命令模板
```bash
git checkout develop
git merge --no-ff feature/<id> -m "Merge PR #N: <scope> (#workorder)"
```

## 复核结论
- 每个模块合并前均通过对应目录 pytest；合并后执行全量回归（9/9，118 项）。
- 合并冲突：无（模块目录隔离；common/server 仅初始化时修改）。
- 被退回记录：PR #12 修复了首轮 CI 暴露的 2 个问题（真实 Git SHA 断言、Schema 转义）。
