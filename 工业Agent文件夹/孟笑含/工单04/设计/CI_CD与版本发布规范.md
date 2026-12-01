# CI/CD 与版本发布规范（工单04 · 三、与 Git 的交互）

> 一句话：**部署动作必须由 Git 触发，线上版本必须能反查回 Git**；禁止脱离版本记录的人工部署。

---

## 1. 分支—环境映射与 Tag 策略

| 分支 | 环境 | 触发 | 说明 |
|---|---|---|---|
| `feature/*` | — | 只跑 lint + 单测 | **禁止**直接部署任何环境 |
| `develop` | 测试环境 | push 自动 | 允许带病数据，但必须写明 |
| `release/*` | 预发环境 | push 自动 | 与生产同配置，走同一套 compose |
| `main` + Tag | **生产** | Tag 触发 | 只接受 `v*` 语义化 Tag |

```bash
# 只有 03-1~03-4 验收通过并打 Tag 后，才允许进入工单04 部署流程
git tag -a v1.0.0 -m "工单04 上线：私有化部署 + 推理加速 + 多端交付"
git push origin v1.0.0
```

**部署清单（每条必填）**：`deploy_tag / commit_sha / 部署时间 / 操作人 / image_digest`
→ 由 `src/verify/deploy_layer.py::_deployment_record` 自动写入
`output/04_2_deploy/deployment_record.json`，人工不得改写。

---

## 2. 流水线（提交即构建）

```yaml
# .github/workflows/ci.yml（GitLab CI 结构相同，已在仓库给出等价 jobs）
on:
  push: { branches: [develop, 'release/*'], tags: ['v*'] }
  pull_request: {}

jobs:
  quality:                    # 任何分支都会跑
    steps:
      - checkout
      - pip install -r deliverables/requirements.txt   # 版本锁定
      - ruff check deliverables/src
      - black --check deliverables/src
      - unittest discover -s deliverables/src/tests    # 集成层 22 项
      - python -m src.runtime.preflight                # 配置自检
  build_and_push:             # 仅 Tag 触发
    if: startsWith(github.ref, 'refs/tags/v')
    steps:
      - IMAGE_TAG="v1.0.0-g${GITHUB_SHA::7}"
      - docker build -t ${REGISTRY}/agent-diag:${IMAGE_TAG} --label revision=${GITHUB_SHA} .
      - docker push ${REGISTRY}/agent-diag:${IMAGE_TAG}
      - echo "${IMAGE_TAG}" > dist/IMAGE_TAG           # 部署清单引用
  release:
    needs: build_and_push
    steps:
      - python scripts/gen_changelog.py                # 变更 / Badcase / Commit
      - python scripts/pack_offline.ps1                # 离线包（含 SHA256SUMS）
```

**硬性规则**

1. 镜像 Tag 必须 `v<semver>-g<commit前7位>`，**禁止 `latest`**（preflight 会拒绝启动）；
2. 任一环节失败即中断，不得带病发布；
3. 依赖锁定：`requirements.txt` 固定版本；模型权重与知识库版本在部署配置中显式声明
   （`MODEL_VERSION` / `KB_VERSION`，关联 DVC/MLflow 版本号），保证「同一 Commit → 同一镜像 → 同一效果」。

---

## 3. 版本追溯链

```
线上版本号  →  Git Commit  →  代码变更  →  Prompt/模型/知识库版本  →  评测报告
```

| 想知道 | 命令 |
|---|---|
| 容器对应哪个 Commit | `docker inspect agent-backend --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'` |
| 这个 Tag 改了什么 | `git show --stat v1.0.1` |
| 两次发布之间 | `git log --oneline v1.0.0..v1.0.1` |
| 线上报错的代码行 | 审计日志拿 `request_id`/时间 → `git log --since=... --until=... -- src/` |
| 用了哪版 Prompt/模型/KB | `/api/meta` 返回 `model_version / kb_version / build` |

---

## 4. 灰度与回滚（P1-7）

| 阶段 | 流量 | 观察时长 | 门槛 |
|---|---|---|---|
| Canary | 5% | 30 min | 准确率 ≥95%、安全拦截率 ≥95%、p95 ≤8s、错误率 ≤1%、成本 ≤1.1× |
| Half | 50% | 2 h | 同上 |
| Full | 100% | — | 同上 |

```powershell
scripts\rollout.ps1 -Stage 5   -Tag v1.0.1-gabc1234
scripts\rollout.ps1 -Stage 50  -Tag v1.0.1-gabc1234
scripts\rollout.ps1 -Stage 100 -Tag v1.0.1-gabc1234
scripts\rollback.ps1 -ToTag v1.0.0-g9f3c21b -Reason "p95=11s 超阈值"
```

**一键回滚**基于「镜像 Tag + 配置版本」：回滚后自动跑健康检查 + 抽检 20 条 Golden 题，
记录 `from/to 版本、原因、操作人、时间、耗时、验证结果`。

---

## 5. 配置与密钥不入库

* `.env`、`secrets/`、`*.key/*.pem/*.crt` 全部在 `.gitignore`（`deploy/.gitignore`）；
* 密钥通过环境变量 / 密钥管理服务注入；镜像构建上下文排除 `.env`；
* 提交前钩子：`scripts/check_no_secrets.py`（正则扫 `Bearer/密码/私钥`），CI 同样执行；
* preflight 对弱口令（`change_me/123456/admin`）直接拒绝启动。
