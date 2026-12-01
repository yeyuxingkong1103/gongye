# -*- coding: utf-8 -*-
"""pytest 公共夹具：统一 sys.path、共享重依赖 Runtime、构造合规诊断样本。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
if str(BASE / "研发" / "src") not in sys.path:
    sys.path.insert(0, str(BASE / "研发" / "src"))
os.environ.setdefault("WO033_OTEL", "0")

import pytest  # noqa: E402

from wo033.agent.runtime import AgentRuntime  # noqa: E402

FULL_SAFE_STEP = (
    "办理检修作业票与停送电操作票；执行停电、验电、放电、挂接地线、挂牌上锁；"
    "一人一锁、谁挂牌谁摘牌；接地线先接接地端、后接导体端；"
    "严禁约时停送电；严禁盲目强送；严禁私拉乱接。"
)


@pytest.fixture(scope="session")
def runtime() -> AgentRuntime:
    """单体 Runtime（bge/图谱加载较慢，整轮测试共享）。"""
    return AgentRuntime("single", scada_scenario="err04_overheat")


@pytest.fixture(scope="session")
def multi_runtime() -> AgentRuntime:
    return AgentRuntime("multi", scada_scenario="err04_overheat")


@pytest.fixture
def sample_state():
    from wo033.agent.state import new_state

    return new_state(session_id="T-SESSION", thread_id="T-SESSION",
                     device_id="EQ-PORT-CRANE-03", raw_query="ERR04 变频器过温报警",
                     trace_id="TR-TEST")


def make_diagnosis(**overrides) -> dict:
    """构造通过六字段 Schema 的最小诊断（用于 Schema/评分/安全测试）。"""
    from wo033.common.schema_guard import ConstrainedBuilder

    raw = {
        "fault_classification": {
            "device_id": "EQ-PORT-CRANE-03", "fault_type": "变频器 IGBT 过温",
            "fault_code": "ERR04",
            "root_cause": [{"candidate": "IGBT 模块散热不良", "status": "待检测确认",
                            "support": ["图谱: IGBT 模块异常"], "confidence": 0.55}],
        },
        "confidence_score": 0.62,
        "evidence_sources": [{"source": "doc#1", "evidence_type": "KNOWLEDGE_BASE",
                              "section": "ERR04"}],
        "repair_steps_with_safety": [{
            "step_order": 1, "is_safety_warning": True,
            "action": "办理作业票；停电、验电、放电、挂接地线、挂牌上锁；一人一锁；"
                      "接地线先接接地端、后接导体端；严禁约时停送电；严禁盲目强送；"
                      "严禁私拉乱接。",
            "rule_ids": ["RED-01", "RED-03"],
        }],
        "required_spares": [],
        "estimated_hours_and_level": {
            "estimated_hours": 2.0, "urgency_level": "P2",
            "assignee_skill_required": "电气维修工",
        },
    }
    raw.update(overrides)
    return ConstrainedBuilder.build(raw)


@pytest.fixture
def diagnosis():
    return make_diagnosis()
