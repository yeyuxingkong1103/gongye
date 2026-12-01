# -*- coding: utf-8 -*-
"""诊断 Agent 入口：状态机 + 记忆 + Schema 校验。"""
import uuid
from pathlib import Path
from src.state import new_state
from src.graph import run as run_graph, Checkpoint
from src.memory import Memory
from src.schema import Diagnosis, Candidate, Evidence


class DiagnosisAgent:
    def __init__(self, workdir):
        self.ckpt = Checkpoint(Path(workdir) / "checkpoint.sqlite")
        self.memory = Memory()

    def diagnose(self, asset_id, symptom, loto_done=None):
        st = new_state(f"S-{uuid.uuid4().hex[:8]}", asset_id, symptom)
        st = run_graph(st, self.ckpt, loto_done=loto_done)
        cands = [Candidate(fault_code=c["fault_code"], cause=c["cause"], confidence=min(c["confidence"], 0.99))
                 for c in st["candidates"]]
        evs = [Evidence(kind=e["kind"], ref=e["ref"], content=e["content"][:200],
                        score=max(0.0, min(1.0, e["score"])), degraded=e.get("degraded", False))
               for e in st["evidence"]]
        if len(evs) < 2 or not cands:
            return {"error": "证据不足", "state": st}
        top = cands[0]
        action = "更换 SP-INV-IGBT-03 并复测母线电压" if top.fault_code == "ERR04" else "按案例步骤排查"
        doc = Diagnosis(session_id=st["session_id"], asset_id=asset_id, symptom=symptom,
                        candidates=cands, evidence=evs, confidence=st["confidence"],
                        need_human=st["need_human"], next_action=action, safety=st["safety"])
        self.memory.short.add({"session": doc.session_id, "symptom": symptom})
        self.memory.episodic.add({"asset_id": asset_id, "fault_code": top.fault_code, "confidence": doc.confidence})
        return doc.model_dump()
