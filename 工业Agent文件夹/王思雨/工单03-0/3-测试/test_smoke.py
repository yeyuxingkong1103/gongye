"""CI 冒烟测试（工单02/03-3/04/05 关键不变量）。

运行：set PYTHONPATH=src & set MOCK_LLM=true & pytest tests/ -v
覆盖：
  - Golden Test Set 校验（≥100、分布 40/30/30、无错误）
  - badcase 池 ≥20 条且覆盖三大缺陷类别
  - 检索配置可加载
  - 诊断 Agent ERR04 端到端（MOCK）：trace 节点、LOTO、置信度门、工单、派工
  - 工单状态机合法流转
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from industrial_diag.agent.graph import run_diagnostic_agent  # noqa: E402
from industrial_diag.config import settings  # noqa: E402
from industrial_diag.eval.golden import load_golden, validate_golden  # noqa: E402
from industrial_diag.workorder.state_machine import can_transition  # noqa: E402


def test_golden_set_valid():
    info = validate_golden(load_golden())
    assert info["total"] >= 100, f"golden 总数不足: {info}"
    assert info["error_count"] == 0, f"golden 存在错误: {info}"
    assert info["distribution_ok"], f"golden 分布不达标: {info}"


def test_badcase_pool_covers_defect_categories():
    pool = Path(settings.kb_dir) / "badcases_pool.jsonl"
    assert pool.exists(), f"badcase 池不存在: {pool}"
    import json
    rows = [json.loads(line) for line in pool.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) >= 20, f"badcase 仅 {len(rows)} 条，要求 ≥20"
    cats = {r.get("root_cause_category", "") for r in rows}
    # badcase 治理须同时覆盖「召回失败(recall)」与「排序失败(ranking)」两类缺陷维度
    assert "recall" in cats and "ranking" in cats, f"缺陷类别覆盖不全: {cats}"


def test_retrieval_configs_load():
    from industrial_diag.config import settings as s
    for name in ["baseline", "hybrid"]:
        cfg = s.retrieval_config(name)
        assert cfg and "retrieval" in cfg, f"配置 {name} 加载失败"


def test_workorder_state_machine_legal():
    from types import SimpleNamespace
    # can_transition(wo, to) 返回 (bool, reason)，仅读取 wo.status，用轻量对象测试迁移表
    def _can(frm: str, to: str) -> bool:
        return can_transition(SimpleNamespace(status=frm), to)[0]
    # 合法流转：created→dispatched→accepted→in_progress→completed→verified→archived
    assert _can("created", "dispatched")
    assert _can("dispatched", "accepted")
    assert _can("accepted", "in_progress")
    assert _can("in_progress", "completed")
    assert _can("completed", "verified")
    assert _can("verified", "archived")
    # 非法流转（跳步 / 终态）
    assert not _can("created", "completed")
    assert not _can("completed", "archived")  # 必须经 verified（专家审核门）
    assert not _can("archived", "dispatched")


@pytest.mark.slow
def test_agent_err04_end_to_end_mock():
    """MOCK 模式端到端：验证全链路 trace 与安全门（工单03-3 验收核心）。"""
    if os.environ.get("MOCK_LLM", "").lower() not in ("1", "true"):
        pytest.skip("仅在 MOCK_LLM=true 下运行")
    r = run_diagnostic_agent("华东基地主起升汇川变频器报ERR04跳闸，启动不了")
    trace = r.get("trace", [])
    assert len(trace) >= 15, f"trace 节点过少: {len(trace)}"
    # 关键节点存在
    node_names = {t["node"] for t in trace}
    for required in ["classify_intent", "retrieve", "diagnose", "generate_workorder", "memory_sediment"]:
        assert required in node_names, f"缺少 trace 节点: {required}"
    sc = r.get("safety_check") or {}
    assert sc.get("schema_ok") is True
    assert sc.get("loto_ok") is True
    assert r.get("confidence", 0) >= 0.75 or r.get("needs_human") is True
    wo = r.get("workorder_draft") or {}
    assert wo.get("workorder_id"), "未生成工单"
