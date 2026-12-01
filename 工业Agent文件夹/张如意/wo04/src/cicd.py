"""CI/CD、分支环境映射、镜像 Tag、灰度记录、回滚演练与 CHANGELOG 模板。

为避免影响统一平台的 pytest 收集，workflow 文件放 wo04/ci/ci.yml，
交付时复制到仓库根 .github/workflows/ci.yml（本目录不落地到仓库根）。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_DIR = ROOT / "ci"
ARTIFACTS = ROOT / "data" / "artifacts"

WORKFLOW_YML = """# 交付时复制到 .github/workflows/ci.yml
name: wo04-agent-ci

on:
  push:
    branches: [develop, "release/**", main]
    tags: ["v*"]
  pull_request:
    branches: [develop, main]

permissions:
  contents: read

jobs:
  static-and-test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - name: 安装锁定依赖
        run: pip install -r requirements.lock
      - name: 静态检查
        run: |
          python -m ruff check delivery/wo04
          python -m black --check delivery/wo04
      - name: 单元测试（逐工单目录，禁止 pytest . 全量收集）
        run: python -m pytest delivery/wo04/tests -q --basetemp=pytest_tmp/wo04
      - name: Docker 配置静态校验（不需要 daemon）
        run: python -c "from delivery.wo04.src.docker_config import validate_compose; r=validate_compose(); assert r['service_count']==8 and r['all_healthcheck'], r"

  build-and-publish:
    needs: static-and-test
    if: startsWith(github.ref, 'refs/tags/v')
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: 计算绑定 Commit 的镜像 Tag
        id: tag
        run: echo "image_tag=${GITHUB_REF_NAME}-g${GITHUB_SHA::7}" >> "$GITHUB_OUTPUT"
      - name: 构建镜像
        run: docker build -f delivery/wo04/docker/Dockerfile.fastapi -t agent-diag:${{ steps.tag.outputs.image_tag }} .
      - name: 推送内网镜像仓库
        run: |
          echo "${{ secrets.REGISTRY_PASSWORD }}" | docker login "$REGISTRY" -u "${{ secrets.REGISTRY_USER }}" --password-stdin
          docker push agent-diag:${{ steps.tag.outputs.image_tag }}
      - name: 生成部署清单（Tag/Commit/时间/操作人）
        run: |
          printf 'tag=%s\ncommit=%s\ntime=%s\noperator=%s\n' \
            "$GITHUB_REF_NAME" "$GITHUB_SHA" "$(date -u +%FT%TZ)" "$GITHUB_ACTOR" > deploy_record.txt
      - name: 触发灰度部署
        run: echo "触发 5% 灰度（deploy_record.txt 随制品归档）"
"""

BRANCH_ENV = {
    "develop": "测试环境",
    "release/*": "预发环境",
    "main": "仅接受 Tag 合并，不直接部署",
    "main 上的 Tag v*": "生产环境（唯一入口）",
    "feature/*": "禁止直接部署生产",
}

IMAGE_TAGGING = {
    "pattern": "agent-diag:v1.0.0-g<commit前7位>",
    "rule": "生产禁止 latest；任一容器可由 Tag 反查唯一 Commit",
    "model_kb_version": "部署配置显式声明模型权重版本与知识库版本（DVC/MLflow 版本号）",
    "secrets": "配置与密钥不入库，通过环境变量/密钥服务注入",
}

CANARY_STAGES = [
    {"stage": "5%", "duration": "30min", "gates": ["诊断准确率不低于基线", "安全拦截率 100%", "p95 时延达标", "Token 成本不超预算"],
     "status": "未实测（需真实生产流量）"},
    {"stage": "50%", "duration": "2h", "gates": ["同上", "无 P0/P1 事件", "低置信度转人工量可接受"],
     "status": "未实测（需真实生产流量）"},
    {"stage": "100%", "duration": "持续", "gates": ["同上", "监控告警规则生效", "回滚预案已演练"],
     "status": "未实测（需真实生产流量）"},
]

ROLLBACK_TEMPLATE = """# 一键回滚演练记录模板（未执行，待生产环境填写）

| 项 | 内容 |
|---|---|
| 演练编号 | DR-2026xx-xx |
| 触发条件 | 例：安全一票否决 / p95 超阈值 / 诊断准确率下降 |
| 回滚前 Tag | v1.0.0-gabcdef1 |
| 回滚目标 Tag | v0.9.9-g1234567（上一个稳定 Tag） |
| 执行人 / 时间 | ____ / ____ |
| 回滚耗时 | ____ 秒（目标 < 300 秒，未实测） |
| 回滚后验证 | 健康检查 200 / 抽样 20 条诊断一致 / 审计日志可查 |
| 结论 | □通过 □不通过（附证据路径） |

回滚命令（示意）：
```bash
docker compose -f docker/docker-compose.yml down
# 切换镜像 Tag 到上一稳定 Tag 后 up -d，配置版本同步回退
```
"""

CHANGELOG_TEMPLATE = """# CHANGELOG 模板

## v1.0.0-g<commit7>（YYYY-MM-DD）
- 本版本变更：（必填）
- 修复 Badcase ID：（必填，如 BC-021）
- 模型 / 知识库版本：（必填）
- 关联 Commit：（必填）
- 灰度结果：5% / 50% / 100% 各阶段指标（未实测则写「未实测」）
"""

CANARY_RECORD = """# 灰度发布记录表（模板，未实测）

| 阶段 | 流量比例 | 时间 | 诊断准确率 | 安全拦截率 | p95 时延 | Token 成本 | 结论 | 操作人 |
|---|---|---|---|---|---|---|---|---|
| 1 | 5% | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 2 | 50% | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 3 | 100% | ____ | ____ | ____ | ____ | ____ | ____ | ____ |

> 指标必须来自生产实测；未达门槛不得进入下一阶段。所有空格填「未实测」前不得声称验收通过。
"""


def generate_files() -> dict:
    CI_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "ci.yml": WORKFLOW_YML,
        "canary-record.md": CANARY_RECORD,
        "rollback-drill.md": ROLLBACK_TEMPLATE,
        "CHANGELOG.template.md": CHANGELOG_TEMPLATE,
    }
    for name, content in files.items():
        (CI_DIR / name).write_text(content, encoding="utf-8")
    return {"dir": str(CI_DIR), "files": sorted(files), "note": "复制到仓库 .github/workflows/ci.yml 方可生效（复制动作未执行）"}


def build_all() -> dict:
    generated = generate_files()
    payload = {
        "module": "wo04",
        "branch_env_mapping": BRANCH_ENV,
        "image_tagging": IMAGE_TAGGING,
        "canary_stages": CANARY_STAGES,
        "generated": generated,
        "measurement_status": "CI 流水线未真实执行（无仓库远端/无 runner）；灰度指标未实测",
        "red_line": "禁止脱离 Git 版本记录的人工部署；镜像必须绑定 Commit",
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "wo04_cicd.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload
