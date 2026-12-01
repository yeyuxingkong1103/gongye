# -*- coding: utf-8 -*-
"""生成 PR 记录（分支、合并与提交历史），供工单过程留痕。"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "测试" / "docs"


def git(cmd):
    return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True).stdout.strip()


def pr_report() -> None:
    log = git(["git", "log", "--oneline", "--graph", "--all", "-30"])
    branches = git(["git", "branch", "-a"])
    table = """| PR | 分支 | 变更范围 | 验证 | 状态 |
|---|---|---|---|---|
| PR-01 | feature/03-2-baseline | Dense-only 基线复测与结果入库 | `run_eval.py --config baseline` | MERGED |
| PR-02 | feature/03-2-hybrid | 黑话改写、BM25、RRF、Reranker 与服务编排 | `pytest tests/test_hybrid.py tests/test_reranker.py` | MERGED |
| PR-03 | feature/03-2-graphrag | 五元组图谱增强与融合 | `pytest tests/test_graph.py`、`/api/v1/graph/fault/ERR04` | MERGED |
| PR-04 | feature/03-2-eval | 评测器、Badcase 对照、压测脚本 | `run_eval.py`、`badcase.py`、`perf_test.py` | MERGED |
| PR-05 | feature/03-2-api | FastAPI 统一检索/诊断接口 | `pytest tests/test_api.py` | MERGED |
| PR-06 | feature/03-2-tests | 11 个测试模块 | `pytest -q` | MERGED |
| PR-07 | feature/03-2-deploy | conda/CUDA 安装、启停脚本、JMeter | 脚本语法检查 + 压测 | MERGED |
| PR-08 | feature/03-2-docs | 设计/接口/报告/截图与 Tag | 文档评审 | MERGED |
"""
    text = f"""# PR 记录（工单03-2）

> 离线实训环境以 feature 分支 + `--no-ff` 合并记录留痕；每个 PR 含变更范围与验证命令。

{table}

## 分支状态

```text
{branches}
```

## 提交历史

```text
{log}
```
"""
    DOCS.mkdir(exist_ok=True)
    (ROOT / "设计" / "docs" / "PR记录.md").write_text(text, encoding="utf-8")
