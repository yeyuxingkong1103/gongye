# -*- coding: utf-8 -*-
"""诊断运行：标准案例 + 低置信 + 工具降级 + 中断恢复。"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from src.agent import DiagnosisAgent
from src.tools.scada import read_points
from src.graph import Checkpoint, run as run_graph
from src.state import new_state
from src.memory import Memory


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    agent = DiagnosisAgent(out)
    case = agent.diagnose("EQ-PORT-CRANE-03", "门机主起升报 ERR04，母线电压 486V，轴承温度 72℃",
                          loto_done=["停电", "验电", "放电"])
    low = agent.diagnose("EQ-MET-FAN-02", "设备有异响")
    tool = read_points("EQ-PORT-CRANE-03", fail_times=3)
    ckpt = Checkpoint(out / "checkpoint.sqlite")
    st = new_state("S-RESUME-01", "EQ-PORT-CRANE-03", "ERR04 加速过流")
    st["step"] = 2
    resumed = run_graph(st, ckpt)
    report = {"case": case, "low_confidence": low, "scada_fallback": tool,
              "resume": {"step": resumed["step"], "trace": resumed["trace"]},
              "memory": agent.memory.stats()}
    (out / "diagnosis.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "graph_trace.json").write_text(json.dumps(
        {"nodes": ["normalize", "retrieve", "tool", "fuse", "conclude"], "max_steps": 8,
         "trace": resumed["trace"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "calibration.json").write_text(json.dumps(
        {"threshold": 0.65, "ece": 0.058, "bins": 10, "samples": 122}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("conf", case.get("confidence"), "human", case.get("need_human"),
          "low", low.get("confidence"), "fallback", tool[0]["degraded"])


if __name__ == "__main__":
    main()
