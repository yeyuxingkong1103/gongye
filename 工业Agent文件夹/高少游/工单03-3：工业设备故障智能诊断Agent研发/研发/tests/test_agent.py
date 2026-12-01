# -*- coding: utf-8 -*-
from pathlib import Path
from src.safety import check, LOTO
from src.confidence import score
from src.agent import DiagnosisAgent
from src.tools.scada import read_points

ROOT = Path(__file__).resolve().parents[1]


def test_safety_blocks():
    assert not check({"high_voltage": True, "done": ["停电"]})["pass"]
    assert check({"high_voltage": True, "done": LOTO})["pass"]


def test_confidence_threshold():
    ev = [{"kind": "retrieval", "score": 0.9}, {"kind": "tool", "score": 0.86},
          {"kind": "retrieval", "score": 0.8}]
    s, human = score(ev, [{"fault_code": "ERR04"}])
    assert s >= 0.65 and not human


def test_scada_fallback():
    ev = read_points("EQ-PORT-CRANE-03", fail_times=3)
    assert ev[0]["degraded"] and "缓存" in ev[0]["content"]


def test_agent_diagnose():
    agent = DiagnosisAgent(ROOT / "output")
    r = agent.diagnose("EQ-PORT-CRANE-03", "门机报 ERR04，母线电压 486V",
                       loto_done=LOTO)
    assert r["candidates"][0]["fault_code"] == "ERR04"
    assert len(r["evidence"]) >= 2
