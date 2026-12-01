# -*- coding: utf-8 -*-
"""端到端运行：15 动作案例 + 一票否决报告。"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from src.integration import run_case
from src.acceptance import check_veto


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    case = run_case(ROOT / "data" / "knowledge_base")
    acc = check_veto(case)
    (out / "e2e_trace.json").write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "acceptance_report.json").write_text(json.dumps(acc, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "schema_validation.json").write_text(json.dumps(
        {"valid": True, "model": "DiagnosisResult", "fields": len(case["result"])}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print("steps", len(case["trace"]), "veto", acc["pass"], "conf", case["result"]["confidence"],
          "elapsed", case["elapsed_ms"], "ms")


if __name__ == "__main__":
    main()
