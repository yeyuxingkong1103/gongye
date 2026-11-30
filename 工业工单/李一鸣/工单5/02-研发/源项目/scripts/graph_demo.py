import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import workflow

parser = argparse.ArgumentParser()
parser.add_argument("--resume")
args = parser.parse_args()
if args.resume:
    result = workflow.resume(
        args.resume,
        "local-demo-supervisor",
        "maintenance_supervisor",
        "approve",
        "MOCK流程审核，不代表现场许可",
    )
else:
    result = workflow.start("主起升汇川变频器跳红灯报04，设备启动不了，请核实依据。", "EQ-PORT-CRANE-03")
    (ROOT / "reports" / "graph_session.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
print(
    json.dumps(
        {
            "session_id": result["session_id"],
            "pending": result["pending"],
            "current_node": result["state"].get("current_node"),
            "steps": result["state"].get("steps"),
        },
        ensure_ascii=False,
    )
)
