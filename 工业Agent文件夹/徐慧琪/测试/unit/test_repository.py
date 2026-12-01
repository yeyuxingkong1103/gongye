"""SQLite 幂等建单、状态机和乐观锁测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发"))

from industrial_core.agent import DiagnosisAgent
from industrial_core.knowledge import KnowledgeBase
from industrial_core.repository import StateConflict, WorkOrderRepository

KNOWLEDGE_ROOT = ROOT / "Electrical-Equipment-Maintenance-System-main" / "Electrical-Equipment-Maintenance-System-main"


@pytest.fixture
def completed_diagnosis(tmp_path: Path) -> tuple[WorkOrderRepository, dict]:
    """使用临时数据库执行真实诊断，避免测试污染运行数据。"""
    repository = WorkOrderRepository(tmp_path / "test.db")
    agent = DiagnosisAgent(KnowledgeBase(KNOWLEDGE_ROOT), repository)
    result = agent.diagnose({"query": "电机轴承温度过高并伴随咔哒异响", "equipment_code": "MOTOR-001"})
    assert result["status"] == "COMPLETED"
    return repository, result


def test_idempotent_create(completed_diagnosis: tuple[WorkOrderRepository, dict]) -> None:
    """同一幂等键第二次返回原工单，数据库数量保持不变。"""
    repository, diagnosis = completed_diagnosis
    first, replay1 = repository.create_work_order(diagnosis, "轴承检修", "张工", ["6208-2Z"], "test-key-0001", "tester")
    second, replay2 = repository.create_work_order(diagnosis, "轴承检修", "张工", ["6208-2Z"], "test-key-0001", "tester")
    assert replay1 is False and replay2 is True
    assert first["work_order_id"] == second["work_order_id"]
    assert len(repository.list_work_orders()) == 1


def test_state_machine_and_optimistic_lock(completed_diagnosis: tuple[WorkOrderRepository, dict]) -> None:
    """合法迁移增加版本，旧版本和非法跳转均返回冲突。"""
    repository, diagnosis = completed_diagnosis
    order, _ = repository.create_work_order(diagnosis, "轴承检修", "张工", [], "test-key-0002", "tester")
    order_id = order["work_order_id"]
    updated = repository.transition(order_id, "PENDING_APPROVAL", 1, "tester", "提交主管审批")
    assert updated["status"] == "PENDING_APPROVAL" and updated["version"] == 2
    with pytest.raises(StateConflict, match="VERSION_CONFLICT"):
        repository.transition(order_id, "APPROVED", 1, "tester", "使用旧版本审批")
    with pytest.raises(StateConflict, match="不允许"):
        repository.transition(order_id, "COMPLETED", 2, "tester", "跳过审批和执行")
    detail = repository.get_work_order(order_id)
    assert len(detail["audit"]) == 2


def test_interrupted_diagnosis_cannot_create_order(tmp_path: Path) -> None:
    """高风险无票诊断被中断，即使直接调用仓储也不能建单。"""
    repository = WorkOrderRepository(tmp_path / "safety.db")
    agent = DiagnosisAgent(KnowledgeBase(KNOWLEDGE_ROOT), repository)
    diagnosis = agent.diagnose({"query": "带电检修高压柜短路跳闸", "equipment_code": "HV-001"})
    assert diagnosis["status"] == "INTERRUPTED"
    with pytest.raises(StateConflict):
        repository.create_work_order(diagnosis, "危险检修", "", [], "test-key-0003", "tester")


def test_dependency_failure_degrades_without_evidence(tmp_path: Path) -> None:
    """依赖故障时零证据、零置信度并禁止建单，避免幻觉。"""
    repository = WorkOrderRepository(tmp_path / "degraded.db")
    agent = DiagnosisAgent(KnowledgeBase(KNOWLEDGE_ROOT), repository)
    diagnosis = agent.diagnose({"query": "电机轴承温度过高", "equipment_code": "MOTOR-001", "simulate_failure": True})
    assert diagnosis["status"] == "DEGRADED"
    assert diagnosis["confidence"] == 0
    assert diagnosis["evidence"] == []
    assert "无法形成有证据" in diagnosis["six_elements"]["root_cause"]
