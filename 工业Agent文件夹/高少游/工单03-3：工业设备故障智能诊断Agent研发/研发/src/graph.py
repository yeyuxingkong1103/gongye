# -*- coding: utf-8 -*-
"""显式状态机：5 节点 + 条件边 + checkpoint + 中断恢复。"""
import json, sqlite3, time
from pathlib import Path
from src.state import new_state
from src.normalizer import normalize_query
from src.tools.scada import read_points
from src.retrieval_tool import search_cases
from src.fusion import fuse
from src.confidence import score as confidence_score
from src.safety import check as safety_check
from src.trace import span

MAX_STEPS = 8
NODES = ["normalize", "retrieve", "tool", "fuse", "conclude"]


class Checkpoint:
    def __init__(self, path):
        self.path = Path(path)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute("CREATE TABLE IF NOT EXISTS ckpt(session_id TEXT PRIMARY KEY, state TEXT, ts REAL)")

    def save(self, sid, state):
        self.conn.execute("INSERT OR REPLACE INTO ckpt VALUES (?,?,?)",
                          (sid, json.dumps(state, ensure_ascii=False), time.time()))
        self.conn.commit()

    def load(self, sid):
        row = self.conn.execute("SELECT state FROM ckpt WHERE session_id=?", (sid,)).fetchone()
        return json.loads(row[0]) if row else None


def run(state, ckpt=None, loto_done=None):
    state.setdefault("trace", [])
    start_step = state.get("step", 0)
    for i in range(start_step, MAX_STEPS):
        state["step"] = i + 1
        node = NODES[min(i, len(NODES) - 1)]
        t0 = time.perf_counter()
        if node == "normalize" and i == 0:
            state["normalized"] = normalize_query(state["symptom"])
        elif node == "retrieve":
            state["evidence"] += search_cases(state["symptom"], 3)
        elif node == "tool":
            state["evidence"] += read_points(state["asset_id"])
        elif node == "fuse":
            nq = state.get("normalized") or {}
            state["candidates"] = fuse(state["evidence"], nq.get("codes", []) + nq.get("code_hints", []))
            state["confidence"], state["need_human"] = confidence_score(state["evidence"], state["candidates"])
        elif node == "conclude":
            state["safety"] = safety_check({"high_voltage": True, "done": loto_done or []})
            state["answer"] = {"confidence": state["confidence"], "need_human": state["need_human"],
                               "safety_pass": state["safety"]["pass"]}
            state["trace"].append(span(node, "完成", t0))
            break
        state["trace"].append(span(node, f"step {i + 1}", t0))
        if ckpt:
            ckpt.save(state["session_id"], state)
        if i >= 4:
            break
    return state


def resume(sid, ckpt):
    st = ckpt.load(sid)
    return run(st, ckpt) if st else None
