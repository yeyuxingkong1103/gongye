import argparse
import json
from pathlib import Path

from app import core

parser = argparse.ArgumentParser()
parser.add_argument("--dataset", type=Path, default=core.GOLDEN)
parser.add_argument("--mode", choices=["full", "retrieval"], default="full")
args = parser.parse_args()
result = core.quality_gate(args.dataset)
print(json.dumps({k: v for k, v in result.items() if k != "detail"}, ensure_ascii=False, indent=2))
raise SystemExit(0 if result["status"] == "PASS" else 2)
